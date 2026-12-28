# run_digi_reco_common.py
# Common Gaudi steering utilities shared across ALLEGRO detector configurations.
#
# Provides:
#   - str2bool              : CLI argument helper
#   - add_parser_args       : register all common CLI options onto a parser
#   - setupSWClusters       : configure sliding-window clustering sequence
#   - setupTopoClusters     : configure topological clustering sequence
#   - run_digi_reco         : full digitization/reconstruction sequence
#
# Specialised steering files only need to set path_to_detector, detectors_to_use,
# and a wire_tracker SimpleNamespace, then call run_digi_reco.

from Gaudi.Configuration import INFO, WARNING, DEBUG
from GaudiKernel.PhysicalConstants import pi

# debug printouts and verbosity: module-level so that they are also seen by the helper functions below,
# set from the --debug and --verbose options in run_digi_reco
debug = False
verbose = False


# ---------------------------------------------------------------------------
# CLI helpers
# ---------------------------------------------------------------------------

def str2bool(v):
    if isinstance(v, bool):
        return v
    if v.lower() in ("yes", "true", "t", "y", "1"):
        return True
    elif v.lower() in ("no", "false", "f", "n", "0"):
        return False
    else:
        import argparse
        raise argparse.ArgumentTypeError("Boolean value expected.")


def ioOutputFile(default):
    """Output file of IOSvc: the one given on the command line of k4run (--IOSvc.Output), if any, since k4run
    applies the command-line options only after this configuration has been read, otherwise the default"""
    import sys
    for i, arg in enumerate(sys.argv):
        if arg.startswith("--IOSvc.Output="):
            return arg.split("=", 1)[1]
        if arg == "--IOSvc.Output" and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


def add_parser_args(parser):
    """Register all common CLI arguments onto *parser* (k4FWCore parseArgs parser)."""
    parser.add_argument("--dataFolder", type=str, help="Path to calibration data folder", default="./")
    parser.add_argument("--includeHCal", type=str2bool, nargs="?", help="Also digitize HCal hits and create ECAL+HCAL clusters", const=True, default=False)
    parser.add_argument("--includeMuon", type=str2bool, nargs="?", help="Also digitize muon hits", const=True, default=False)
    parser.add_argument("--saveHits", type=str2bool, nargs="?", help="Save G4 hits", const=True, default=False)
    parser.add_argument("--saveCells", type=str2bool, nargs="?", help="Save cell collections", const=True, default=False)
    parser.add_argument("--keepUncalibratedCells", type=str2bool, nargs="?", help="Save uncalibrated cell collections", const=True, default=False)
    parser.add_argument("--addNoise", type=str2bool, nargs="?", help="Add noise to cells (ECAL barrel only)", const=True, default=False)
    parser.add_argument("--addCrosstalk", type=str2bool, nargs="?", help="Add cross-talk to cells (ECAL barrel only)", const=True, default=False)
    parser.add_argument("--addTruthTracks", type=str2bool, nargs="?", help="Add reco-level tracks (smeared truth tracks)", const=True, default=False)
    parser.add_argument("--addTracks", type=str2bool, nargs="?", help="Add reco-level tracks", const=True, default=False)
    parser.add_argument("--doSWClustering", type=str2bool, nargs="?", help="Enable or disable sliding window clustering", const=True, default=True)
    parser.add_argument("--createClusterCellCollections", type=str2bool, nargs="?", help="Create new cluster cell collections or just link clusters to cells in standard cell collections", const=True, default=True)
    parser.add_argument("--doTopoClustering", type=str2bool, nargs="?", help="Enable or disable topo clustering", const=True, default=True)
    parser.add_argument("--calibrateClusters", type=str2bool, nargs="?", help="Apply MVA calibration to clusters", const=True, default=False)
    parser.add_argument("--reconstructPi0s", type=str2bool, nargs="?", help="Search for cluster pairs consistent with the pi0 hypothesis", const=True, default=True)
    parser.add_argument("--runPhotonID", type=str2bool, nargs="?", help="Apply BDT-based photon ID tool to clusters", const=True, default=False)
    parser.add_argument("--runTRAPPIST", type=str2bool, nargs="?", help="Run TRAPPIST-based photon/pi0 ID", const=True, default=False)
    parser.add_argument("--runTrkHitDigitization", type=str2bool, nargs="?", help="Digitize tracker hits", const=True, default=False)
    parser.add_argument("--siDigitizer", type=str.lower, choices=["vtxdigitizer", "ddplanardigi", "vtxdigitizerdetailed"], help="Digitizer for silicon tracker hits: vtxdigitizer (smear truth), ddplanardigi or vtxdigitizerdetailed (projection-based)", default="ddplanardigi")
    parser.add_argument("--runTrkFinder", type=str2bool, nargs="?", help="Run Geometric Graph Track Finding (GGTF) on digitized tracker hits", const=True, default=False)
    parser.add_argument("--runTrkFitter", type=str2bool, nargs="?", help="Run track fitter on tracks found by GGTF", const=True, default=False)
    parser.add_argument("--runConformalTracking", type=str2bool, nargs="?", help="Run conformal tracking on digitized tracker hits", const=True, default=False)
    parser.add_argument("--runTrkValidation", type=str2bool, nargs="?", help="Run tracking validation (of GGTF + GenFit, and of conformal tracking if enabled)", const=True, default=False)
    parser.add_argument("--debug", type=str2bool, nargs="?", help="Print debug information", const=True, default=False)
    parser.add_argument("--verbose", type=str2bool, nargs="?", help="Set the output level of all algorithms to DEBUG", const=True, default=False)


# ---------------------------------------------------------------------------
# Clustering helpers
# ---------------------------------------------------------------------------
# Both functions receive:
#   TopAlg           - the mutable list of top-level algorithms (modified in-place)
#   outputSaveClusters - the mutable list of cluster collection names to save (modified in-place)
#   cfg              - a SimpleNamespace (or any object) carrying detector/run parameters:
#                        cfg.IDs                       : dict mapping subdetector key -> system ID
#                        cfg.ecalBarrelLayers          : int
#                        cfg.ecalEndcapLayers          : int
#                        cfg.hcalBarrelLayers          : int
#                        cfg.ecalBarrelThetaWeights    : list[float]
#                        cfg.ecalBarrelUpstreamParameters   : list
#                        cfg.ecalBarrelDownstreamParameters : list
#                        cfg.dataFolder                : str
#                        cfg.doCreateClusterCellCollection : bool
#                        cfg.logEWeightInPhotonID      : bool

def setupSWClusters(inputCells,
                    inputReadouts,
                    outputClusters,
                    clusteringThreshold,
                    applyUpDownstreamCorrections,
                    applyMVAClusterEnergyCalibration,
                    addShapeParameters,
                    addPi0RecoTool,
                    runPhotonIDTool,
                    runTRAPPISTTool,
                    TopAlg,
                    outputSaveClusters,
                    cfg,
                    clusterType="StandardSize",
                    recentrePositionWindow=False):

    from Configurables import CaloTowerToolFCCee
    from Configurables import CreateCaloClustersSlidingWindowFCCee

    # Towers: by default the calorimeter grid (pi/320 in theta, 2pi/768 in phi)
    deltaThetaTower = 4 * 0.009817477 / 4
    deltaPhiTower = 2 * 2 * pi / 1536.
    thetaMinTower = 0.0
    thetaMaxTower = pi

    # Clustering parameters - phi-theta window sizes
    if clusterType == "ReducedSize":
        windT = 7; windP = 9
        posT  = 5; posP  = 7
        dupT  = 7; dupP  = 9
        finT  = 7; finP  = 9
    elif clusterType == "MuonSize":
        windT = 3; windP = 5
        posT  = 3; posP  = 5
        dupT  = 3; dupP  = 5
        finT  = 3; finP  = 5
        # towers = cells of the muon tagger (segmentation of MuonTaggerPhiTheta.xml,
        # barrel and endcap: phi_bins=704, grid_size_theta=0.0087266,
        # offset_theta=0.1047277 = centre of the first theta bin).
        # The tower tool counts the theta towers from thetaMax, so thetaMax
        # must be a cell edge (pi - thetaMin, as pi/2 is a cell centre)
        deltaThetaTower = 0.0087266
        deltaPhiTower = 2 * pi / 704.
        thetaMinTower = 0.1047277 - deltaThetaTower / 2
        thetaMaxTower = pi - thetaMinTower
    else:  # default StandardSize
        windT = 9;  windP = 17
        posT  = 5;  posP  = 11
        dupT  = 7;  dupP  = 13
        finT  = 9;  finP  = 17

    cells   = []
    caloIDs = []
    for (k, v) in inputCells.items():
        cells.append(v)
        caloIDs.append(cfg.IDs[k])
    # DEBUG
    if debug:
        print("Clustering parameters for Create" + outputClusters + ":")
        print("Input cells:", cells)
        print("Calo IDs:", caloIDs)
    # note: caloIDs is optional, needed only when createClusterCellCollection=True to save in metadata the mapping between
    # cell collections and systemID
    towerTool = CaloTowerToolFCCee(outputClusters + "TowerTool",
                                   deltaThetaTower=deltaThetaTower, deltaPhiTower=deltaPhiTower,
                                   thetaMin=thetaMinTower, thetaMax=thetaMaxTower,
                                   phiMin=-pi, phiMax=pi,
                                   cells=cells,
                                   calorimeterIDs=caloIDs,
                                   nSubDetectors=3,
                                   OutputLevel=INFO)

    # note that the energyThreshold cut seems to be on ET rather than E...
    clusterAlg = CreateCaloClustersSlidingWindowFCCee("Create" + outputClusters,
                                                      towerTool=towerTool,
                                                      nThetaWindow=windT, nPhiWindow=windP,
                                                      nThetaPosition=posT, nPhiPosition=posP,
                                                      nThetaDuplicates=dupT, nPhiDuplicates=dupP,
                                                      nThetaFinal=finT, nPhiFinal=finP,
                                                      energyThreshold=clusteringThreshold,
                                                      energySharingCorrection=False,
                                                      recentrePositionWindow=recentrePositionWindow,
                                                      createClusterCellCollection=cfg.doCreateClusterCellCollection,
                                                      OutputLevel=INFO
                                                      )
    clusterAlg.clusters.Path = outputClusters
    clusterAlg.clusterCells.Path = outputClusters.replace("Clusters", "Cluster") + "Cells"
    TopAlg += [clusterAlg]
    outputSaveClusters.append(outputClusters)

    if applyUpDownstreamCorrections:
        # note that this only works for ecal barrel given various hardcoded quantities
        # to be generalized, pass more input parameters to function
        from Configurables import CorrectCaloClusters
        correctClusterAlg = CorrectCaloClusters("Correct" + outputClusters,
                                                inClusters=clusterAlg.clusters.Path,
                                                outClusters="Corrected" + clusterAlg.clusters.Path,
                                                systemIDs=[cfg.IDs["ECAL_Barrel"]],
                                                numLayers=[cfg.ecalBarrelLayers],
                                                firstLayerIDs=[0],
                                                lastLayerIDs=[cfg.ecalBarrelLayers - 1],
                                                readoutNames=[inputReadouts["ECAL_Barrel"]],
                                                upstreamParameters=cfg.ecalBarrelUpstreamParameters,
                                                upstreamFormulas=[['[0]+[1]/(x-[2])', '[0]+[1]/(x-[2])']],
                                                downstreamParameters=cfg.ecalBarrelDownstreamParameters,
                                                downstreamFormulas=[['[0]+[1]*x', '[0]+[1]/sqrt(x)', '[0]+[1]/x']],
                                                OutputLevel=INFO
                                                )
        TopAlg += [correctClusterAlg]

    if addShapeParameters:
        if outputClusters.startswith(("EMBCaloClusters", "EMECCaloClusters", "CaloClusters")):
            from Configurables import AugmentClustersFCCee
            if outputClusters.startswith("EMBCaloClusters"):
                augmentClusterAlg = AugmentClustersFCCee("Augment" + outputClusters,
                                                         inClusters=clusterAlg.clusters.Path,
                                                         outClusters="Augmented" + clusterAlg.clusters.Path,
                                                         systemIDs=[cfg.IDs["ECAL_Barrel"]],
                                                         systemNames=["EMB"],
                                                         numLayers=[cfg.ecalBarrelLayers],
                                                         readoutNames=[inputReadouts["ECAL_Barrel"]],
                                                         layerFieldNames=["layer"],
                                                         thetaRecalcWeights=[cfg.ecalBarrelThetaWeights],
                                                         # do_photon_shapeVar=runPhotonIDTool,
                                                         do_photon_shapeVar=True,  # we want these variables to train the photon ID BDT (but only for ECAL-only clusters!)
                                                         do_widthTheta_logE_weights=cfg.logEWeightInPhotonID,
                                                         OutputLevel=INFO
                                                         )
            elif outputClusters.startswith("EMECCaloClusters"):
                augmentClusterAlg = AugmentClustersFCCee("Augment" + outputClusters,
                                                         inClusters=clusterAlg.clusters.Path,
                                                         outClusters="Augmented" + clusterAlg.clusters.Path,
                                                         systemIDs=[cfg.IDs["ECAL_Endcap"]],
                                                         systemNames=["EMEC"],
                                                         numLayers=[cfg.ecalEndcapLayers],
                                                         readoutNames=[inputReadouts["ECAL_Endcap"]],
                                                         layerFieldNames=["layer"],
                                                         thetaRecalcWeights=[[-1]*cfg.ecalEndcapLayers],
                                                         do_photon_shapeVar=False,
                                                         do_widthTheta_logE_weights=cfg.logEWeightInPhotonID,
                                                         OutputLevel=INFO
                                                         )
            elif outputClusters.startswith("CaloClusters"):
                # temporary to demonstrate possibility of doing an MVA calibration of pions reconstructed by ECAL+HCAL
                augmentClusterAlg = AugmentClustersFCCee("Augment" + outputClusters,
                                                         inClusters=clusterAlg.clusters.Path,
                                                         outClusters="Augmented" + clusterAlg.clusters.Path,
                                                         #systemIDs=caloIDs,
                                                         #systemNames=["EMB", "EMEC", "HCALB", "HCALEC"],
                                                         #numLayers=[cfg.ecalBarrelLayers, cfg.ecalEndcapLayers, cfg.hcalBarrelLayers, cfg.hcalEndcapLayers],
                                                         #readoutNames=[inputReadouts["ECAL_Barrel"], inputReadouts["ECAL_Endcap"], inputReadouts["HCAL_Barrel"], inputReadouts["HCAL_Endcap"]],
                                                         #layerFieldNames=["layer"]*4,  # would make more sense to use pseudolayers for endcaps
                                                         #thetaFieldNames=["theta"]*4,  # will be ignored for systems!=EMB
                                                         #moduleFieldNames=["module"]*4,  # will be ignored for systems!=EMB
                                                         #thetaRecalcWeights=[cfg.ecalBarrelThetaWeights, [-1]*cfg.ecalEndcapLayers, [-1]*cfg.hcalBarrelLayers, [-1]*cfg.hcalEndcapLayers],
                                                         systemIDs=[cfg.IDs["ECAL_Barrel"],cfg.IDs["HCAL_Barrel"]],
                                                         systemNames=["EMB", "HCALB"],
                                                         numLayers=[cfg.ecalBarrelLayers, cfg.hcalBarrelLayers],
                                                         readoutNames=[inputReadouts["ECAL_Barrel"], inputReadouts["HCAL_Barrel"]],
                                                         layerFieldNames=["layer"]*2,
                                                         thetaFieldNames=["theta"]*2,  # will be ignored for systems!=EMB
                                                         moduleFieldNames=["module"]*2,  # will be ignored for systems!=EMB
                                                         thetaRecalcWeights=[cfg.ecalBarrelThetaWeights, [-1]*cfg.hcalBarrelLayers],
                                                         do_photon_shapeVar=False,
                                                         do_widthTheta_logE_weights=cfg.logEWeightInPhotonID,
                                                         OutputLevel=INFO
                                                         )
            TopAlg += [augmentClusterAlg]
            # since the non-decorated version of the clusters will be dropped, we update the list of clusters for which we store the truth links
            outputSaveClusters.append("Augmented" + clusterAlg.clusters.Path)
            outputSaveClusters.remove(clusterAlg.clusters.Path)
        else:
            addShapeParameters = False

    # tool to identify resolved pi0->two photon cluster candidates
    # see: https://indico.cern.ch/event/1483299/contributions/6488594/attachments/3056315/5403634/ALLEGRO_photon_pi0_20250424.pdf
    # FIXME: massPeak, massLow and massHigh values were determined using topoclusters and should be re-evaluated for SW clusters
    if addPi0RecoTool:
        if addShapeParameters:
            inClusters = augmentClusterAlg.outClusters.Path
        else:
            inClusters = clusterAlg.clusters.Path

        from Configurables import PairCaloClustersPi0
        Pi0RecoAlg = PairCaloClustersPi0(
            "resolvedPi0FromClusterPair" + outputClusters,
            inClusters=inClusters,
            unpairedClusters="Unpaired" + inClusters,
            pairedClusters="Paired" + inClusters,
            reconstructedPi0="ResolvedPi0Particle" + outputClusters,
            massPeak=0.122201, # values determined from a study based on topoclusters, to be updated
            massLow=0.0754493,
            massHigh=0.153543,
            OutputLevel=INFO
        )
        TopAlg += [Pi0RecoAlg]

    if runTRAPPISTTool:
        if not addPi0RecoTool:
            print("TRAPPIST tool cannot be run if invariant mass-based pi0 reconstruction is not enabled")
            runTRAPPISTTool = False
        else:
            inClusters = Pi0RecoAlg.unpairedClusters.Path

            from Configurables import TRAPPISTPi0PhotonInference
            TRAPPISTInferenceAlg = TRAPPISTPi0PhotonInference(
                "TRAPPIST" + outputClusters,
                inClusters=[inClusters],
                outClusters=[inClusters + "WithScore"],
                ONNXModelPath=cfg.dataFolder + "TRAPPIST_SWclustering.onnx",
                OutputLevel=INFO,
            )

            from Configurables import ClusterPi0PhotonID

            Pi0PhotonIDAlg = ClusterPi0PhotonID(
                "IdentifiedPi0TRAPPISTScore" + outputClusters,
                inClusters=TRAPPISTInferenceAlg.outClusters,
                outParticles=["TRAPPISTParticles" + outputClusters],
                outParticleIDs=["TRAPPISTParticleIDs" + outputClusters],
                Threshold=0.5,
                OutputLevel=INFO,
            )

            TopAlg += [TRAPPISTInferenceAlg]
            TopAlg += [Pi0PhotonIDAlg]

    if applyMVAClusterEnergyCalibration:
        # note that this only works for ecal barrel given various hardcoded quantities
        inClusters = ""
        if addShapeParameters:
            inClusters = augmentClusterAlg.outClusters.Path
        else:
            inClusters = clusterAlg.clusters.Path

        from Configurables import CalibrateCaloClusters
        calibrateClustersAlg = CalibrateCaloClusters("Calibrate" + outputClusters,
                                                     inClusters=inClusters,
                                                     outClusters="Calibrated" + clusterAlg.clusters.Path,
                                                     systemIDs=[cfg.IDs["ECAL_Barrel"]],
                                                     systemNames=["EMB"],
                                                     numLayers=[cfg.ecalBarrelLayers],
                                                     firstLayerIDs=[0],
                                                     readoutNames=[inputReadouts["ECAL_Barrel"]],
                                                     layerFieldNames=["layer"],
                                                     calibrationFile=cfg.dataFolder + "lgbm_calibration-CaloClusters.onnx",
                                                     OutputLevel=INFO
                                                     )
        TopAlg += [calibrateClustersAlg]

    if runPhotonIDTool:
        if not addShapeParameters:
            print("Photon ID tool cannot be run if shower shape parameters are not calculated")
            runPhotonIDTool = False
        else:
            inClusters = ""
            if applyMVAClusterEnergyCalibration:
                inClusters = calibrateClustersAlg.outClusters.Path
            else:
                inClusters = augmentClusterAlg.outClusters.Path

            from Configurables import PhotonIDTool
            photonIDAlg = PhotonIDTool("PhotonID" + outputClusters,
                                       inClusters=inClusters,
                                       outClusters="PhotonID" + inClusters,
                                       mvaModelFile=cfg.dataFolder + "bdt-photonid-weights-EMBCaloClusters.onnx",
                                       mvaInputsFile=cfg.dataFolder + "bdt-photonid-settings-EMBCaloClusters.json",
                                       OutputLevel=INFO
                                       )
            TopAlg += [photonIDAlg]


def setupTopoClusters(inputCells,
                      inputReadouts,
                      outputClusters,
                      clusteringThreshold,
                      neighboursMap,
                      noiseMap,
                      applyUpDownstreamCorrections,
                      applyMVAClusterEnergyCalibration,
                      addShapeParameters,
                      addPi0RecoTool,
                      runPhotonIDTool,
                      runTRAPPISTTool,
                      TopAlg,
                      outputSaveClusters,
                      cfg):

    from Configurables import TopoCaloNeighbours
    from Configurables import TopoCaloNoisyCells
    from Configurables import CaloTopoClusterFCCee

    # list of input cells and of calorimeter systemIDs
    cells   = []
    caloIDs = []
    for (k, v) in inputCells.items():
        cells.append(v)
        caloIDs.append(cfg.IDs[k])

    # Clustering parameters
    seedSigma          = 6
    neighbourSigma     = 2
    lastNeighbourSigma = 0

    # tool providing the map of cell neighbours
    neighboursTool = TopoCaloNeighbours(outputClusters + "NeighboursMap",
                                        fileName=neighboursMap,
                                        OutputLevel=INFO)

    # tool providing expected noise levels per cell
    noiseTool = TopoCaloNoisyCells(outputClusters + "NoiseMap",
                                   fileName=noiseMap,
                                   OutputLevel=INFO)

    # algorithm creating the topoclusters
    clusterAlg = CaloTopoClusterFCCee("Create" + outputClusters,
                                      cells=cells,
                                      clusters=outputClusters,
                                      clusterCells=outputClusters.replace("Clusters", "Cluster") + "Cells",
                                      neigboursTool=neighboursTool,
                                      noiseTool=noiseTool,
                                      seedSigma=seedSigma,
                                      neighbourSigma=neighbourSigma,
                                      lastNeighbourSigma=lastNeighbourSigma,
                                      minClusterEnergy=clusteringThreshold,
                                      calorimeterIDs=caloIDs,
                                      createClusterCellCollection=cfg.doCreateClusterCellCollection,
                                      OutputLevel=INFO)
    TopAlg += [clusterAlg]
    outputSaveClusters.append(outputClusters)

    if applyUpDownstreamCorrections:
        # note that this only works for ecal barrel given various hardcoded quantities
        # to be generalized, pass more input parameters to function
        from Configurables import CorrectCaloClusters
        correctClusterAlg = CorrectCaloClusters("Correct" + outputClusters,
                                                inClusters=clusterAlg.clusters.Path,
                                                outClusters="Corrected" + clusterAlg.clusters.Path,
                                                systemIDs=[cfg.IDs["ECAL_Barrel"]],
                                                numLayers=[cfg.ecalBarrelLayers],
                                                firstLayerIDs=[0],
                                                lastLayerIDs=[cfg.ecalBarrelLayers - 1],
                                                readoutNames=[inputReadouts["ECAL_Barrel"]],
                                                upstreamParameters=cfg.ecalBarrelUpstreamParameters,
                                                upstreamFormulas=[['[0]+[1]/(x-[2])', '[0]+[1]/(x-[2])']],
                                                downstreamParameters=cfg.ecalBarrelDownstreamParameters,
                                                downstreamFormulas=[['[0]+[1]*x', '[0]+[1]/sqrt(x)', '[0]+[1]/x']],
                                                OutputLevel=INFO
                                                )
        TopAlg += [correctClusterAlg]

    if addShapeParameters:
        if outputClusters.startswith(("EMBCaloTopoClusters", "EMECCaloTopoClusters", "CaloTopoClusters")):
            from Configurables import AugmentClustersFCCee
            if outputClusters.startswith("EMBCaloTopoClusters"):
                augmentClusterAlg = AugmentClustersFCCee("Augment" + outputClusters,
                                                         inClusters=clusterAlg.clusters.Path,
                                                         outClusters="Augmented" + clusterAlg.clusters.Path,
                                                         systemIDs=[cfg.IDs["ECAL_Barrel"]],
                                                         systemNames=["EMB"],
                                                         numLayers=[cfg.ecalBarrelLayers],
                                                         readoutNames=[inputReadouts["ECAL_Barrel"]],
                                                         layerFieldNames=["layer"],
                                                         thetaRecalcWeights=[cfg.ecalBarrelThetaWeights],
                                                         # do_photon_shapeVar=runPhotonIDTool,
                                                         do_photon_shapeVar=True,  # we want these variables to train the photon ID BDT
                                                         do_widthTheta_logE_weights=cfg.logEWeightInPhotonID,
                                                         OutputLevel=INFO
                                                         )
            elif outputClusters.startswith("EMECCaloTopoClusters"):
                augmentClusterAlg = AugmentClustersFCCee("Augment" + outputClusters,
                                                         inClusters=clusterAlg.clusters.Path,
                                                         outClusters="Augmented" + clusterAlg.clusters.Path,
                                                         systemIDs=[cfg.IDs["ECAL_Endcap"]],
                                                         systemNames=["EMEC"],
                                                         numLayers=[cfg.ecalEndcapLayers],
                                                         readoutNames=[inputReadouts["ECAL_Endcap"]],
                                                         layerFieldNames=["layer"],
                                                         thetaRecalcWeights=[[-1]*cfg.ecalEndcapLayers],
                                                         do_photon_shapeVar=False,
                                                         do_widthTheta_logE_weights=cfg.logEWeightInPhotonID,
                                                         OutputLevel=INFO
                                                         )
            elif outputClusters.startswith("CaloTopoClusters"):
                # temporary to demonstrate possibility of doing an MVA calibration of pions reconstructed by ECAL+HCAL
                augmentClusterAlg = AugmentClustersFCCee("Augment" + outputClusters,
                                                         inClusters=clusterAlg.clusters.Path,
                                                         outClusters="Augmented" + clusterAlg.clusters.Path,
                                                         #systemIDs=caloIDs,
                                                         #systemNames=["EMB", "EMEC", "HCALB", "HCALEC"],
                                                         #numLayers=[cfg.ecalBarrelLayers, cfg.ecalEndcapLayers, cfg.hcalBarrelLayers, cfg.hcalEndcapLayers],
                                                         #readoutNames=[inputReadouts["ECAL_Barrel"], inputReadouts["ECAL_Endcap"], inputReadouts["HCAL_Barrel"], inputReadouts["HCAL_Endcap"]],
                                                         #layerFieldNames=["layer"]*4,  # would make more sense to use pseudolayers for endcaps
                                                         #thetaFieldNames=["theta"]*4,  # will be ignored for systems!=EMB
                                                         #moduleFieldNames=["module"]*4,  # will be ignored for systems!=EMB
                                                         #thetaRecalcWeights=[cfg.ecalBarrelThetaWeights, [-1]*cfg.ecalEndcapLayers, [-1]*cfg.hcalBarrelLayers, [-1]*cfg.hcalEndcapLayers],
                                                         systemIDs=[cfg.IDs["ECAL_Barrel"],cfg.IDs["HCAL_Barrel"]],
                                                         systemNames=["EMB", "HCALB"],
                                                         numLayers=[cfg.ecalBarrelLayers, cfg.hcalBarrelLayers],
                                                         readoutNames=[inputReadouts["ECAL_Barrel"], inputReadouts["HCAL_Barrel"]],
                                                         layerFieldNames=["layer"]*2,
                                                         thetaFieldNames=["theta"]*2,  # will be ignored for systems!=EMB
                                                         moduleFieldNames=["module"]*2,  # will be ignored for systems!=EMB
                                                         thetaRecalcWeights=[cfg.ecalBarrelThetaWeights, [-1]*cfg.hcalBarrelLayers],
                                                         do_photon_shapeVar=False,
                                                         do_widthTheta_logE_weights=cfg.logEWeightInPhotonID,
                                                         OutputLevel=INFO
                                                         )
            TopAlg += [augmentClusterAlg]
            # since the non-decorated version of the clusters will be dropped, we update the list of clusters for which we store the truth links
            outputSaveClusters.append("Augmented" + clusterAlg.clusters.Path)
            outputSaveClusters.remove(clusterAlg.clusters.Path)
        else:
            addShapeParameters = False

    # tool to identify resolved pi0->two photon cluster candidates
    # see: https://indico.cern.ch/event/1483299/contributions/6488594/attachments/3056315/5403634/ALLEGRO_photon_pi0_20250424.pdf
    if addPi0RecoTool:
        if addShapeParameters:
            inClusters = augmentClusterAlg.outClusters.Path
        else:
            inClusters = clusterAlg.clusters.Path

        from Configurables import PairCaloClustersPi0
        Pi0RecoAlg = PairCaloClustersPi0(
            "resolvedPi0FromClusterPair" + outputClusters,
            inClusters=inClusters,
            unpairedClusters="Unpaired" + inClusters,
            pairedClusters="Paired" + inClusters,
            reconstructedPi0="ResolvedPi0Particle" + outputClusters,
            massPeak=0.122201, # values determined from a dedicated study
            massLow=0.0754493,
            massHigh=0.153543,
            OutputLevel=INFO
        )
        TopAlg += [Pi0RecoAlg]

    if runTRAPPISTTool:
        if not addPi0RecoTool:
            print("TRAPPIST tool cannot be run if invariant mass-based pi0 reconstruction is not enabled")
            runTRAPPISTTool = False
        else:
            inClusters = Pi0RecoAlg.unpairedClusters.Path

            from Configurables import TRAPPISTPi0PhotonInference
            TRAPPISTInferenceAlg = TRAPPISTPi0PhotonInference(
                "TRAPPIST" + outputClusters,
                inClusters=[inClusters],
                outClusters=[inClusters + "WithScore"],
                ONNXModelPath=cfg.dataFolder + "TRAPPIST_topoclustering.onnx",
                OutputLevel=INFO,
            )

            from Configurables import ClusterPi0PhotonID

            Pi0PhotonIDAlg = ClusterPi0PhotonID(
                "IdentifiedPi0TRAPPISTScore" + outputClusters,
                inClusters=TRAPPISTInferenceAlg.outClusters,
                outParticles=["TRAPPISTParticles" + outputClusters],
                outParticleIDs=["TRAPPISTParticleIDs" + outputClusters],
                Threshold=0.5,
                OutputLevel=INFO,
            )

            TopAlg += [TRAPPISTInferenceAlg]
            TopAlg += [Pi0PhotonIDAlg]

    if applyMVAClusterEnergyCalibration:
        # note that this only works for ecal barrel given various hardcoded quantities
        inClusters = ""
        if addShapeParameters:
            inClusters = "Augmented" + clusterAlg.clusters.Path
        else:
            inClusters = clusterAlg.clusters.Path

        from Configurables import CalibrateCaloClusters
        calibrateClustersAlg = CalibrateCaloClusters("Calibrate" + outputClusters,
                                                     inClusters=inClusters,
                                                     outClusters="Calibrated" + clusterAlg.clusters.Path,
                                                     systemIDs=[cfg.IDs["ECAL_Barrel"]],
                                                     systemNames=["EMB"],
                                                     numLayers=[cfg.ecalBarrelLayers],
                                                     firstLayerIDs=[0],
                                                     readoutNames=[inputReadouts["ECAL_Barrel"]],
                                                     layerFieldNames=["layer"],
                                                     calibrationFile=cfg.dataFolder + "lgbm_calibration-CaloTopoClusters.onnx",
                                                     OutputLevel=INFO
                                                     )
        TopAlg += [calibrateClustersAlg]

    if runPhotonIDTool:
        if not addShapeParameters:
            print("Photon ID tool cannot be run if shower shape parameters are not calculated")
            runPhotonIDTool = False
        else:
            inClusters = ""
            if applyMVAClusterEnergyCalibration:
                inClusters = calibrateClustersAlg.outClusters.Path
            else:
                inClusters = augmentClusterAlg.outClusters.Path

            from Configurables import PhotonIDTool
            photonIDAlg = PhotonIDTool("PhotonID" + outputClusters,
                                       inClusters=inClusters,
                                       outClusters="PhotonID" + inClusters,
                                       mvaModelFile=cfg.dataFolder + "bdt-photonid-weights-EMBCaloTopoClusters.onnx",
                                       mvaInputsFile=cfg.dataFolder + "bdt-photonid-settings-EMBCaloTopoClusters.json",
                                       OutputLevel=INFO)
            TopAlg += [photonIDAlg]


# ---------------------------------------------------------------------------
# Main digitization/reconstruction function
# ---------------------------------------------------------------------------

def run_digi_reco(path_to_detector, detectors_to_use, wire_tracker):
    """Run the full ALLEGRO digitization and reconstruction sequence.

    Parameters
    ----------
    path_to_detector : str
        Absolute path to the detector compact directory (ending with '/').
    detectors_to_use : list[str]
        List of XML filenames (relative to path_to_detector) that describe the
        detector geometry to load.
    wire_tracker : SimpleNamespace
        Bundle of wire-tracker-specific configuration.  Required attributes:
          det_id_key               - constant name in DectDimensions.xml, e.g. 'DetID_STT'
          id_name                  - key used in the IDs dict, e.g. 'STT'
          hit_collection           - e.g. 'STTCollection'
          digi_collection          - e.g. 'STTDigis'
          sim_digi_links           - e.g. 'STTDigisSimAssociationCollection'
          dNdx_output_collection
          dNdx_Zmax_param
          dNdx_Zmin_param
          dNdx_Rmin_param
          dNdx_Rmax_param
          dNdx_fill_factor
          digi_algo_name           - e.g. 'WireTrackerV1'
          dchi_name                - e.g. 'STT_o1_v01'
          is_stt                   - bool, pass isSTT=True to WireTrackerDigi_v01 if True
          drop_hits                - initial value of the dropWireHits flag
          drop_hits_command        - collection pattern to drop, e.g. 'STTCollection*'
          readoutWindowDuration_ns - duration of readout window in ns
    """

    import os
    from types import SimpleNamespace

    #
    # SETTINGS
    #

    # - default settings, that can be overridden via CLI
    inputfile = "ALLEGRO_sim.root"             # input file produced with ddsim - can be overridden with IOSvc.Input
    outputfile = "ALLEGRO_sim_digi_reco.root"  # output file produced by this steering file - can be overridden with IOSvc.Output
    Nevts = -1                                 # -1 means all events in input file (can be overridden with -n or --num-events option of k4run
    dataFolderDef = "./"                       # directory containing the calibration files

    # - general settings not set via CLI
    filterNoiseThreshold = -1                  # if addNoise is true, and filterNoiseThreshold is >0, will filter away cells with abs(energy) below filterNoiseThreshold * expected sigma(noise)
    # filterNoiseThreshold = 2                 # if addNoise is true, and filterNoiseThreshold is >0, will filter away cells with abs(energy) below filterNoiseThreshold * expected sigma(noise)
    saveGaudiHists = False                     # save Gaudi::accumulator hists to separate ROOT files (they are filled by e.g. the DDPlanarDigi digitisers and ConformalTracking)

    # - general settings set via CLI
    from k4FWCore.parseArgs import parser
    add_parser_args(parser)
    # override dataFolder default to the value set above
    parser.set_defaults(dataFolder=dataFolderDef)

    opts = parser.parse_known_args()[0]
    dataFolder = opts.dataFolder                        # directory containing the calibration files
    runHCal = opts.includeHCal                          # if false, it will produce only ECAL clusters. if true, it will also produce ECAL+HCAL clusters
    runMuon = opts.includeMuon                          # if false, it will not digitize muon hits
    addNoise = opts.addNoise                            # add noise or not to the cell energy
    addCrosstalk = opts.addCrosstalk                    # switch on/off the crosstalk
    addTruthTracks = opts.addTruthTracks                # add truth tracks or not
    addRecoTracks = opts.addTracks                      # add reco-levelh tracks or not (will turn on tracker hit digitization, track finding and fitting
    runTrkHitDigitization = opts.runTrkHitDigitization  # digitize tracker hits (DDPlanarDigi as default)
    siDigitizer = opts.siDigitizer                      # digitizer for silicon tracker hits (vtxdigitizer, ddplanardigi or vtxdigitizerdetailed)
    runTrkFinder = opts.runTrkFinder                    # run GGTF on digitized tracker hits
    runTrkFitter = opts.runTrkFitter                    # run track fitter on tracks
    runConformalTracking = opts.runConformalTracking    # run conformal tracking on digitized tracker hits
    runTrkValidation = opts.runTrkValidation            # run tracking validation
    global debug, verbose
    debug = opts.debug                                  # print some debug statements
    verbose = opts.verbose                              # as debug and in addition set the output level of all algorithms to DEBUG

    # ensure consistency among options
    if verbose: debug = True
    if runTrkValidation and not runConformalTracking: addRecoTracks = True  # track validation needs tracks (GGTF + GenFit if conformal tracking is not run)
    if addRecoTracks: runTrkFitter = True               # tracks need track fitting
    if runTrkFitter: runTrkFinder = True                # track fitter needs track finder
    if runTrkFinder: runTrkHitDigitization = True       # track finding needs tracker hit digitization
    if runConformalTracking: runTrkHitDigitization = True  # conformal tracking needs tracker hit digitization

    # - what to save in output file
    #
    # by default drop uncalibrated cells, but can keep for tests and debugging
    dropUncalibratedCells = not opts.keepUncalibratedCells

    # for big productions, save significant space removing hits and cells
    # however, hits and cluster cells might be wanted for small productions for detailed event displays
    # cluster cells are not needed for the training of the MVA energy regression nor the photon ID since needed quantities are stored in cluster shapeParameters
    saveHits = opts.saveHits
    saveCells = opts.saveCells
    # only save cluster cells if the user creates these collections
    saveClusterCells = opts.createClusterCellCollections

    dropLumiCalHits = True

    # for tracker hits there is a single hit/readout cell so not much gain by dropping them, especially if the corresponding digitized cells (smeared hits) have not been added to output
    # dropVertexHits = True
    # dropWireHits = True
    # dropSiWrHits = True
    # dropMuonHits = True
    dropVertexHits = False
    dropWireHits = wire_tracker.drop_hits
    dropSiWrHits = False
    dropMuonHits = False


    # ECAL barrel parameters for digitization
    # TODO: extract number of layers (for ECAL and HCAL) directly from the detector segmentations
    ecalBarrelLayers = 11
    # e-, 10 GeV, flat theta, B field off
    # ecalBarrelSamplingFraction = [0.3800493723322256] * 1 + [0.13494147915064658] * 1 + [0.142866851721152] * 1 + [0.14839315921940666] * 1 + [0.15298362570665006] * 1 + [0.15709704561942747] * 1 + [0.16063717490147533] * 1 + [0.1641723795419055] * 1 + [0.16845490287689746] * 1 + [0.17111520115997653] * 1 + [0.1730605163148862] * 1
    # e-, 20 GeV, flat theta, B field on
    # LAr+Pb
    ecalBarrelSamplingFraction = [0.3790943904011486] * 1 + [0.1355600584387894] * 1 + [0.14628210607758893] * 1 + [0.15274136994224854] * 1 + [0.15817255837886351] * 1 + [0.16290355087527258] * 1 + [0.1674201708055751] * 1 + [0.1715846423182708] * 1 + [0.17558662106635545] * 1 + [0.18002243792463576] * 1 + [0.18288329976007917] * 1
    # LKr+W
    # ecalBarrelSamplingFraction = [0.4806159038189229, 0.2822724529941907, 0.29324811578621524, 0.2996356722403102, 0.3047116566166906, 0.3090324459212472, 0.3133282052725273, 0.3173868504112048, 0.3215311396527887, 0.32516920330802673, 0.3318488881234955]

    ecalBarrelUpstreamParameters = [[0.028158491043365624, -1.564259408365951, -76.52312805346982, 0.7442903558010191, -34.894692961350195, -74.19340877431723]]
    ecalBarrelDownstreamParameters = [[0.00010587711361028165, 0.0052371999097777355, 0.69906696456064, -0.9348243433360095, -0.0364714212117143, 8.360401126995626]]
    if ecalBarrelSamplingFraction and len(ecalBarrelSamplingFraction) > 0:
        assert (ecalBarrelLayers == len(ecalBarrelSamplingFraction))
    # ECAL endcap parameters for digitization
    # the turbine endcap has calibration "layers" in the both the z and radial
    # directions, for each of the three wheels.  So the total number of layers
    # is given by:
    #
    #   ECalEndcapNumCalibZLayersWheel1*ECalEndcapNumCalibRhoLayersWheel1
    #  +ECalEndcapNumCalibZLayersWheel2*ECalEndcapNumCalibRhoLayersWheel2
    #  +ECalEndcapNumCalibZLayersWheel3*ECalEndcapNumCalibRhoLayersWheel3
    #
    # which in the current design is 5*10+1*14+1*34 = 98
    # NB some cells near the inner and outer edges of the calorimeter are difficult
    # to calibrate as they are not part of the core of well-contained showers.
    # The calibrated values can be <0 or >1 for such cells, so these nonsenical
    # numbers are replaced by 1
    ecalEndcapLayers = 98
    ecalEndcapSamplingFraction = [0.0897818] * 1+ [0.221318] * 1+ [0.0820002] * 1+ [0.994281] * 1+ [0.0414437] * 1+ [0.1148] * 1+ [0.178831] * 1+ [0.142449] * 1+ [0.181206] * 1+ [0.342843] * 1+ [0.137479] * 1+ [0.176479] * 1+ [0.153273] * 1+ [0.195836] * 1+ [0.0780405] * 1+ [0.150202] * 1+ [0.17846] * 1+ [0.164886] * 1+ [0.175758] * 1+ [0.10836] * 1+ [0.160243] * 1+ [0.183373] * 1+ [0.171818] * 1+ [0.194848] * 1+ [0.111899] * 1+ [0.170704] * 1+ [0.188455] * 1+ [0.178164] * 1+ [0.209113] * 1+ [0.105241] * 1+ [0.180637] * 1+ [0.192206] * 1+ [0.186096] * 1+ [0.211962] * 1+ [0.112019] * 1+ [0.180344] * 1+ [0.195684] * 1+ [0.190778] * 1+ [0.218259] * 1+ [0.118516] * 1+ [0.207786] * 1+ [0.204474] * 1+ [0.207048] * 1+ [0.225913] * 1+ [0.111325] * 1+ [0.147875] * 1+ [0.195625] * 1+ [0.173326] * 1+ [0.175449] * 1+ [0.104087] * 1+ [0.153645] * 1+ [0.161263] * 1+ [0.165499] * 1+ [0.171758] * 1+ [0.175789] * 1+ [0.180657] * 1+ [0.184563] * 1+ [0.187876] * 1+ [0.191762] * 1+ [0.19426] * 1+ [0.197959] * 1+ [0.199021] * 1+ [0.204428] * 1+ [0.195709] * 1+ [0.151751] * 1+ [0.171477] * 1+ [0.165509] * 1+ [0.172565] * 1+ [0.172961] * 1+ [0.175534] * 1+ [0.177989] * 1+ [0.18026] * 1+ [0.181898] * 1+ [0.183912] * 1+ [0.185654] * 1+ [0.187515] * 1+ [0.190408] * 1+ [0.188794] * 1+ [0.193699] * 1+ [0.192287] * 1+ [0.19755] * 1+ [0.190943] * 1+ [0.218553] * 1+ [0.161085] * 1+ [0.373086] * 1+ [0.122495] * 1+ [0.21103] * 1+ [1] * 1+ [0.138686] * 1+ [0.0545171] * 1+ [1] * 1+ [1] * 1+ [0.227945] * 1+ [0.0122872] * 1+ [0.00437334] * 1+ [0.00363533] * 1+ [1] * 1+ [1] * 1
    if ecalEndcapSamplingFraction and len(ecalEndcapSamplingFraction) > 0:
        assert (ecalEndcapLayers == len(ecalEndcapSamplingFraction))

    resegmentECalBarrel = False

    ecalEndcapWheels = 3
    hcalBarrelLayers = 13
    hcalEndcapLayers = 22

    # - parameters for clustering (could also be made configurable via CLI)
    doSWClustering = opts.doSWClustering
    doTopoClustering = opts.doTopoClustering
    doCreateClusterCellCollection = opts.createClusterCellCollections  # create new collection with clustered cells or just link from cluster to original input cell collections
                                                                       # this applies to both SW and Topo cluster cell collections
    outputSaveClusters = []  # list of clusters for which we want to create the truth links

    # cluster energy corrections
    # simple parametrisations of up/downstream losses for ECAL-only clusters
    # not to be applied for ECAL+HCAL clustering
    # superseded by MVA calibration, but can be turned on here for the purpose of testing that the code is not broken - will end up in separate cluster collection
    applyUpDownstreamCorrections = False

    # BDT regression from total cluster energy and fraction of energy in each layer (after correction for sampling fraction)
    # not to be applied (yet) for ECAL+HCAL clustering (MVA trained only on ECAL so far)
    # applyMVAClusterEnergyCalibration = True
    applyMVAClusterEnergyCalibration = opts.calibrateClusters

    # calculate cluster energy and barycenter per layer and save it as extra parameters
    addShapeParameters = True
    ecalBarrelThetaWeights = [-1, 3.0, 3.0, 3.0, 4.25, 4.0, 4.0, 4.0, 4.0, 4.0, 4.0]  # to be recalculated for V03, separately for topo and calo clusters...
    # ecalBarrelThetaWeights = [-1]*11

    # re-centre in theta the position window of the sliding-window clusters of the ECAL barrel on the tower of their
    # barycentre (recentrePositionWindow of CreateCaloClustersSlidingWindowFCCee): smaller S-curve of the cluster theta
    recentrePositionWindow = True

    # run photon ID algorithm
    # not run by default in production, but to be turned on here for the purpose of testing that the code is not broken
    # currently off till we provide the onnx files
    # runPhotonIDTool = False
    runPhotonIDTool = opts.runPhotonID
    logEWeightInPhotonID = False

    # resolved pi0 reconstruction by cluster pairing
    addPi0RecoTool = opts.reconstructPi0s

    # run TRAPPIST-based photon/pi0 ID
    # For the details see: https://indico.cern.ch/event/1603697/#2-photon-pi0-classification-st
    runTRAPPISTTool = opts.runTRAPPIST
    #
    # ALGORITHMS AND SERVICES SETUP
    #
    TopAlg = []  # alg sequence
    ExtSvc = []  # list of external services


    # Event counter
    from Configurables import EventCounter
    eventCounter = EventCounter("EventCounter",
                                OutputLevel=INFO,
                                Frequency=10)
    TopAlg += [eventCounter]
    # add a message sink service if you want a summary table at the end (not needed..)
    # ExtSvc += ["Gaudi::Monitoring::MessageSvcSink"]

    # CPU information
    from Configurables import AuditorSvc, ChronoAuditor
    chra = ChronoAuditor()
    audsvc = AuditorSvc()
    audsvc.Auditors = [chra]
    ExtSvc += [audsvc]


    # Detector geometry
    # prefix all xmls with path_to_detector
    # if K4GEO is empty, this should use relative path to working directory
    from Configurables import GeoSvc
    geoservice = GeoSvc("GeoSvc",
                        # DEBUG also prints the dd4hep::DEBUG messages of the k4geo C++ drivers
                        OutputLevel=DEBUG if verbose else INFO
                        )

    geoservice.detectors = [
        os.path.join(path_to_detector, _det) for _det in detectors_to_use
    ]
    ExtSvc += [geoservice]

    # retrieve subdetector IDs and some other constants from the detector xml files:
    # all <constant> elements are collected starting from the main xml file(s) in detectors_to_use and recursively
    # following their <include ref="..."/> elements (paths relative to the including file, ${VAR} expanded from the
    # environment). As in DD4hep, the first definition of a constant is used if it is defined more than once.
    # geoConstants["NAME"] evaluates the expression of the constant NAME, including units (lengths are returned in
    # mm) and references to other constants
    import math
    import xml.etree.ElementTree as ET

    class GeoConstants(dict):
        def __init__(self, expressions, sources):
            super().__init__(mm=1., cm=10., m=1000., um=1.e-3, micrometer=1.e-3, nm=1.e-6,
                             pi=math.pi, sqrt=math.sqrt, sin=math.sin, cos=math.cos, tan=math.tan)
            self.expressions = expressions
            self.sources = sources

        def __missing__(self, name):
            if name not in self.expressions:
                raise RuntimeError(f"Constant {name} not found in {detectors_to_use} or the xml files they include")
            try:
                value = eval(self.expressions[name], {"__builtins__": {}}, self)
            except Exception as e:
                raise RuntimeError(f"Could not evaluate constant {name} = '{self.expressions[name]}' "
                                   f"from {self.sources[name]}: {e}") from e
            self[name] = value
            return value

    def collectConstants(xmlFile, expressions, sources, visited):
        xmlFile = os.path.normpath(os.path.abspath(xmlFile))
        if xmlFile in visited:
            return
        visited.add(xmlFile)
        if not os.path.isfile(xmlFile):
            # e.g. ${DD4hepINSTALL}/DDDetectors/compact/detector_types.xml if DD4hepINSTALL is not set
            if debug:
                print(f"WARNING: xml file {xmlFile} not found, its constants will not be available")
            return
        # ElementTree drops xml comments, so commented-out includes and constants are ignored
        for element in ET.parse(xmlFile).getroot().iter():
            if element.tag == 'constant':
                name, value = element.get('name'), element.get('value')
                if name not in expressions:
                    expressions[name] = value
                    sources[name] = xmlFile
                elif value != expressions[name]:
                    print(f"WARNING: constant {name} = '{value}' in {xmlFile} ignored, "
                          f"already defined as '{expressions[name]}' in {sources[name]}")
            elif element.tag == 'include' and element.get('ref'):
                ref = os.path.expandvars(element.get('ref'))
                collectConstants(os.path.join(os.path.dirname(xmlFile), ref), expressions, sources, visited)

    expressions, sources = {}, {}
    for xmlFile in geoservice.detectors:
        collectConstants(xmlFile, expressions, sources, set())
    geoConstants = GeoConstants(expressions, sources)

    # subdetector IDs, e.g. IDs["VXD_Barrel"] for DetID_VXD_Barrel (DetID_Muon_Endcap_1 is stored as IDs["Muon_Endcap"])
    IDs = {}
    for detIDName in ['DetID_VXD_Barrel', 'DetID_VXD_Disks', wire_tracker.det_id_key, 'DetID_SiWr_Barrel',
                      'DetID_SiWr_Disks', 'DetID_ECAL_Barrel', 'DetID_ECAL_Endcap', 'DetID_HCAL_Barrel',
                      'DetID_HCAL_Endcap', 'DetID_Muon_Barrel', 'DetID_Muon_Endcap_1']:
        key = detIDName[6:-2] if detIDName == 'DetID_Muon_Endcap_1' else detIDName[6:]
        IDs[key] = int(geoConstants[detIDName])

    if debug:
        print("Subdetector IDs:")
        print(IDs)

    siWrapperNlayers = int(geoConstants['SiWr_nLayers'])
    print("Number of SiWr layers from xml:", siWrapperNlayers, "(from", geoConstants.sources['SiWr_nLayers'] + ")")

    # Input/Output handling
    from k4FWCore import IOSvc
    from Configurables import EventDataSvc
    io_svc = IOSvc("IOSvc")
    io_svc.Input = inputfile
    io_svc.Output = outputfile
    ExtSvc += [EventDataSvc("EventDataSvc")]

    if addTruthTracks or runTrkHitDigitization or addNoise:
        ExtSvc += ["RndmGenSvc"]


    # Tracking
    # Create tracks from gen particles
    if addTruthTracks:
        from Configurables import TracksFromGenParticles
        tracksFromGenParticles = TracksFromGenParticles("CreateTracksFromGenParticles",
                                                        InputGenParticles=["MCParticles"],
                                                        InputSimTrackerHits=["VertexBarrelCollection",
                                                                             "VertexEndcapCollection",
                                                                             wire_tracker.hit_collection,
                                                                             "SiWrBCollection",
                                                                             "SiWrDCollection"],
                                                        OutputTracks=["TracksFromGenParticles"],
                                                        OutputMCRecoTrackParticleAssociation=["TracksFromGenParticlesAssociation"],
                                                        ExtrapolateToECal=True,
                                                        KeepOnlyBestExtrapolation=False,
                                                        TrackerIDs=[IDs["VXD_Barrel"],
                                                                    IDs["VXD_Disks"],
                                                                    IDs[wire_tracker.id_name],
                                                                    IDs["SiWr_Barrel"],
                                                                    IDs["SiWr_Disks"]],
                                                        OutputLevel=INFO)
        TopAlg += [tracksFromGenParticles]

        # Calculate dNdx from tracks
        from Configurables import TrackdNdxDelphesBased
        from Gaudi.Configuration import ERROR
        dNdxFromTracks = TrackdNdxDelphesBased("dNdxFromTracks",
                                               InputLinkCollection=tracksFromGenParticles.OutputMCRecoTrackParticleAssociation,
                                               OutputCollection=[wire_tracker.dNdx_output_collection],
                                               ZmaxParameterName=wire_tracker.dNdx_Zmax_param,
                                               ZminParameterName=wire_tracker.dNdx_Zmin_param,
                                               RminParameterName=wire_tracker.dNdx_Rmin_param,
                                               RmaxParameterName=wire_tracker.dNdx_Rmax_param,
                                               FillFactor=wire_tracker.dNdx_fill_factor,
                                               OutputLevel=ERROR)
        TopAlg += [dNdxFromTracks]


    # Tracker digitization
    if runTrkHitDigitization:
        import math
        # different sensors for inner and outer barrel/disks layers (see https://indico.cern.ch/event/1244371/contributions/5350233)
        # but assume DRD3 OCTOPUS resolutions (see https://indico.cern.ch/event/1702794/contributions/7161947/attachments/3320556/5945016/ALLEGRO_ID_INTRODUCTION_28July.pdf)
        # pixel pitches [mm] from the detector xmls: x and y follow grid_size_x and grid_size_y of the readout
        # segmentations (barrels: x = phi, y = z; disks: x = r, y = phi)
        innerVertexPitch_x = geoConstants["VTXIB_pitch_phi"]
        innerVertexPitch_y = geoConstants["VTXIB_pitch_z"]
        # 3 for the IDEA inner vertex detector, 4 for the ultra-light one, 5 for FCC-SEED
        # (selected in $K4GEO/FCCee/IDEA/compact/IDEA_o1_v04/VertexComplete_o1_v04.xml)
        innerVertexNlayers = int(geoConstants["nInnerVertexLayers"])
        if debug:
            print("Inner vertex barrel number of layers:", innerVertexNlayers, "(from", geoConstants.sources["nInnerVertexLayers"] + ")")
            print("Inner vertex barrel pitch x (phi) [mm]:", innerVertexPitch_x, "(from", geoConstants.sources["VTXIB_pitch_phi"] + ")")
            print("Inner vertex barrel pitch y (z) [mm]:", innerVertexPitch_y, "(from", geoConstants.sources["VTXIB_pitch_z"] + ")")
        innerVertexResolution_x = 0.003 # [mm], assume 3 µm resolution for DRD3 OCTOPUS sensors
        innerVertexResolution_y = 0.003 # [mm], assume 3 µm resolution for DRD3 OCTOPUS sensors
        innerVertexResolution_t = 5     # [ns], assume 5 ns timing resolution from time-over-threshold for DRD3 OCTOPUS sensors

        outerVertexPitch_x = geoConstants["VTXOB_pitch_phi"]
        outerVertexPitch_y = geoConstants["VTXOB_pitch_z"]
        outerVertexBarrelNlayers = 2
        if debug:
            print("Outer vertex barrel number of layers:", outerVertexBarrelNlayers)
            print("Outer vertex barrel pitch x (phi) [mm]:", outerVertexPitch_x, "(from", geoConstants.sources["VTXOB_pitch_phi"] + ")")
            print("Outer vertex barrel pitch y (z) [mm]:", outerVertexPitch_y, "(from", geoConstants.sources["VTXOB_pitch_z"] + ")")
        outerVertexResolution_x = 0.003 # [mm], assume 3 µm resolution for DRD3 OCTOPUS sensors
        outerVertexResolution_y = 0.003 # [mm], assume 3 µm resolution for DRD3 OCTOPUS sensors
        outerVertexResolution_t = 5     # [ns], assume 5 ns timing resolution from time-over-threshold for DRD3 OCTOPUS sensors

        vertexDisksNlayers = 3
        vertexDisksPitch_x = geoConstants["VTXD_pitch_r"]
        vertexDisksPitch_y = geoConstants["VTXD_pitch_phi"]
        if debug:
            print("Vertex disks number of layers:", vertexDisksNlayers)
            print("Vertex disks pitch x (r) [mm]:", vertexDisksPitch_x, "(from", geoConstants.sources["VTXD_pitch_r"] + ")")
            print("Vertex disks pitch y (phi) [mm]:", vertexDisksPitch_y, "(from", geoConstants.sources["VTXD_pitch_phi"] + ")")

        # silicon wrapper hits parameters
        siWrapperResolution_t = 0.040                  # [ns], assume 40 ps timing resolution per hit
        # one pitch per layer, indexed by the layer field of the cellID: in the barrel, both staves of a layer have
        # the same layer ID (the id of the <layer> element in the k4geo xml)
        siWrBarrelPitch_x = [geoConstants[f"SiWrB_pitch_phi{layer}"] for layer in range(siWrapperNlayers)]
        siWrBarrelPitch_y = [geoConstants[f"SiWrB_pitch_z{layer}"] for layer in range(siWrapperNlayers)]
        siWrDisksPitch_x = [geoConstants[f"SiWrD_pitch_r{layer}"] for layer in range(siWrapperNlayers)]
        siWrDisksPitch_y = [geoConstants[f"SiWrD_pitch_phi{layer}"] for layer in range(siWrapperNlayers)]
        if debug:
            print("SiWr barrel pitch x (phi) [mm]:", siWrBarrelPitch_x, "(from", geoConstants.sources["SiWrB_pitch_phi0"] + ")")
            print("SiWr barrel pitch y (z) [mm]:", siWrBarrelPitch_y, "(from", geoConstants.sources["SiWrB_pitch_z0"] + ")")
            print("SiWr disks pitch x (r) [mm]:", siWrDisksPitch_x, "(from", geoConstants.sources["SiWrD_pitch_r0"] + ")")
            print("SiWr disks pitch y (phi) [mm]:", siWrDisksPitch_y, "(from", geoConstants.sources["SiWrD_pitch_phi0"] + ")")
        # assume binary readout
        siWrBarrelResolution_x = [pitch / math.sqrt(12) for pitch in siWrBarrelPitch_x]
        siWrBarrelResolution_y = [pitch / math.sqrt(12) for pitch in siWrBarrelPitch_y]
        siWrDisksResolution_x = [pitch / math.sqrt(12) for pitch in siWrDisksPitch_x]
        siWrDisksResolution_y = [pitch / math.sqrt(12) for pitch in siWrDisksPitch_y]

        # Define arguments for digitizers
        vxd_barrel_digi_args = {
            "IsStrip": False,
            "ResolutionU": [innerVertexResolution_x]*innerVertexNlayers + [outerVertexResolution_x]*outerVertexBarrelNlayers,
            "ResolutionV": [innerVertexResolution_y]*innerVertexNlayers + [outerVertexResolution_y]*outerVertexBarrelNlayers,
            "ResolutionT": [innerVertexResolution_t]*innerVertexNlayers + [outerVertexResolution_t]*outerVertexBarrelNlayers,
            "SimTrackHitCollectionName": ["VertexBarrelCollection"],
            "SimTrkHitRelCollection": ["VTXBSimDigiLinks"],
            "SubDetectorName": "Vertex",
            "TrackerHitCollectionName": ["VTXBDigis"],
            "ForceHitsOntoSurface": True,
            "CellIDBits": 32,
        }

        vxd_endcap_digi_args = {
            "IsStrip": False,
            "ResolutionU": [outerVertexResolution_x]*vertexDisksNlayers,
            "ResolutionV": [outerVertexResolution_y]*vertexDisksNlayers,
            "ResolutionT": [outerVertexResolution_t]*vertexDisksNlayers,
            "SimTrackHitCollectionName": ["VertexEndcapCollection"],
            "SimTrkHitRelCollection": ["VTXDSimDigiLinks"],
            "SubDetectorName": "VertexDisks",
            "TrackerHitCollectionName": ["VTXDDigis"],
            "ForceHitsOntoSurface": True,
            "CellIDBits": 32,
        }

        siWr_barrel_digi_args = {
            "IsStrip": False,
            "ResolutionU": siWrBarrelResolution_x,
            "ResolutionV": siWrBarrelResolution_y,
            "ResolutionT": [siWrapperResolution_t]*len(siWrBarrelResolution_x),
            "SimTrackHitCollectionName": ["SiWrBCollection"],
            "SimTrkHitRelCollection": ["SiWrBSimDigiLinks"],
            "SubDetectorName": "SiWrB",
            "TrackerHitCollectionName": ["SiWrBDigis"],
            "ForceHitsOntoSurface": True,
            "CellIDBits": 32,
        }

        siWr_endcap_digi_args = {
            "IsStrip": False,
            "ResolutionU": siWrDisksResolution_x,
            "ResolutionV": siWrDisksResolution_y,
            "ResolutionT": [siWrapperResolution_t]*len(siWrDisksResolution_x),
            "SimTrackHitCollectionName": ["SiWrDCollection"],
            "SimTrkHitRelCollection": ["SiWrDSimDigiLinks"],
            "SubDetectorName": "SiWrD",
            "TrackerHitCollectionName": ["SiWrDDigis"],
            "ForceHitsOntoSurface": True,
            "CellIDBits": 32,
        }


        if siDigitizer == "vtxdigitizer":
            # digitize silicon hits through VTXdigitizer (smearing truth hits)
            from Configurables import VTXdigitizer
            vtxb_digitizer = VTXdigitizer("VTXBdigitizer",
                                          inputSimHits=vxd_barrel_digi_args["SimTrackHitCollectionName"][0],
                                          outputDigiHits=vxd_barrel_digi_args["TrackerHitCollectionName"][0],
                                          outputSimDigiAssociation= vxd_barrel_digi_args["SimTrkHitRelCollection"][0],
                                          detectorName=vxd_barrel_digi_args["SubDetectorName"],
                                          readoutName=vxd_barrel_digi_args["SimTrackHitCollectionName"][0],
                                          xResolution=vxd_barrel_digi_args["ResolutionU"],  # mm, r-phi direction
                                          yResolution=vxd_barrel_digi_args["ResolutionV"],  # mm, z direction
                                          tResolution=vxd_barrel_digi_args["ResolutionT"],  # ns
                                          forceHitsOntoSurface=False,
                                          OutputLevel=INFO
                                          )
            TopAlg += [vtxb_digitizer]

            vtxd_digitizer = VTXdigitizer("VTXDdigitizer",
                                          inputSimHits=vxd_endcap_digi_args["SimTrackHitCollectionName"][0],
                                          outputDigiHits=vxd_endcap_digi_args["TrackerHitCollectionName"][0],
                                          outputSimDigiAssociation= vxd_endcap_digi_args["SimTrkHitRelCollection"][0],
                                          detectorName=vxd_endcap_digi_args["SubDetectorName"],
                                          readoutName=vxd_endcap_digi_args["SimTrackHitCollectionName"][0],
                                          xResolution=vxd_endcap_digi_args["ResolutionU"],  # mm, r direction
                                          yResolution=vxd_endcap_digi_args["ResolutionV"],  # mm, phi direction
                                          tResolution=vxd_endcap_digi_args["ResolutionT"],  # ns
                                          forceHitsOntoSurface=False,
                                          OutputLevel=INFO
                                          )
            TopAlg += [vtxd_digitizer]

            siwrb_digitizer = VTXdigitizer("SiWrBdigitizer",
                                          inputSimHits=siWr_barrel_digi_args["SimTrackHitCollectionName"][0],
                                          outputDigiHits=siWr_barrel_digi_args["TrackerHitCollectionName"][0],
                                          outputSimDigiAssociation= siWr_barrel_digi_args["SimTrkHitRelCollection"][0],
                                          detectorName=siWr_barrel_digi_args["SubDetectorName"],
                                          readoutName=siWr_barrel_digi_args["SimTrackHitCollectionName"][0],
                                          xResolution=siWr_barrel_digi_args["ResolutionU"],  # mm, r-phi direction
                                          yResolution=siWr_barrel_digi_args["ResolutionV"],  # mm, z direction
                                          tResolution=siWr_barrel_digi_args["ResolutionT"],  # ns
                                          forceHitsOntoSurface=False,
                                          OutputLevel=INFO
                                          )
            TopAlg += [siwrb_digitizer]

            siwrd_digitizer = VTXdigitizer("SiWrDdigitizer",
                                           inputSimHits=siWr_endcap_digi_args["SimTrackHitCollectionName"][0],
                                           outputDigiHits=siWr_endcap_digi_args["TrackerHitCollectionName"][0],
                                           outputSimDigiAssociation= siWr_endcap_digi_args["SimTrkHitRelCollection"][0],
                                           detectorName=siWr_endcap_digi_args["SubDetectorName"],
                                           readoutName=siWr_endcap_digi_args["SimTrackHitCollectionName"][0],
                                           xResolution=siWr_endcap_digi_args["ResolutionU"],  # mm, r direction
                                           yResolution=siWr_endcap_digi_args["ResolutionV"],  # mm, phi direction
                                           tResolution=siWr_endcap_digi_args["ResolutionT"],  # ns
                                           forceHitsOntoSurface=False,
                                           OutputLevel=INFO
                                           )
            TopAlg += [siwrd_digitizer]

        elif siDigitizer == "ddplanardigi":
            # digitize vertex hits through "native" DDPlanarDigi
            from Configurables import DDPlanarDigi

            VXDBarrelDigitizer = DDPlanarDigi(
                "VXDBarrelDigitizer",
                **vxd_barrel_digi_args,
                OutputLevel=INFO
            )

            VXDEndcapDigitizer = DDPlanarDigi(
                "VXDEndcapDigitizer",
                **vxd_endcap_digi_args,
                OutputLevel=INFO
            )

            SiWrBarrelDigitizer = DDPlanarDigi(
                "SiWrBarrelDigitizer",
                **siWr_barrel_digi_args,
                OutputLevel=INFO
            )

            SiWrEndcapDigitizer = DDPlanarDigi(
                "SiWrEndcapDigitizer",
                **siWr_endcap_digi_args,
                OutputLevel=INFO
            )

            TopAlg += [ VXDBarrelDigitizer ]
            TopAlg += [ VXDEndcapDigitizer ]
            TopAlg += [ SiWrBarrelDigitizer ]
            TopAlg += [ SiWrEndcapDigitizer ]

        elif siDigitizer == "vtxdigitizerdetailed":

            # use projection-based digitiser
            # note: in order to work, barrel detector need ZPlanarData extension and disks need ZDiskPetalsData extension
            # both containing layer information
            # from which the sensor thickness is determined
            # see also https://github.com/key4hep/k4geo/blob/e1ba7bc3e0d7291ebe3f6a02abfa784f879e36cb/detector/tracker/VertexEndcap_o1_v06_geo.cpp#L117
            from Configurables import VTXdigitizerDetailed

            VXDBarrelDigitizer = VTXdigitizerDetailed(
                "VXDBarrelDigitizer",
                inputSimHits="VertexBarrelCollection",
                outputDigiHits="VTXBDigis",
                outputSimDigiAssociation="VTXBSimDigiLinks",
                detectorName="Vertex",  # compound detector: inner and outer vertex barrels both write to VertexBarrelCollection
                PixSizePhi=[innerVertexPitch_x]*innerVertexNlayers + [outerVertexPitch_x]*outerVertexBarrelNlayers,  # FIXME check x/y vs phi/theta
                PixSizeTheta=[innerVertexPitch_y]*innerVertexNlayers + [outerVertexPitch_y]*outerVertexBarrelNlayers,  # FIXME check x/y vs phi/theta
                tResolution=vxd_barrel_digi_args["ResolutionT"],
                Threshold=500.0,  # initial guess for ARCADIA-like sensors
                ThresholdSmearing=50.0,  # 10% of threshold
                OutputLevel=INFO,
                DebugHistos=False,
                DebugFileName="Debug_VTXBarrelDigitizer.root",
            )

            VXDEndcapDigitizer = VTXdigitizerDetailed(
                "VXDEndcapDigitizer",
                inputSimHits="VertexEndcapCollection",
                outputDigiHits="VTXDDigis",
                outputSimDigiAssociation="VTXDSimDigiLinks",
                detectorName="VertexDisks",
                PixSizePhi=[vertexDisksPitch_x]*vertexDisksNlayers,  # FIXME check x/y vs phi/theta
                PixSizeTheta=[vertexDisksPitch_y]*vertexDisksNlayers,  # FIXME check x/y vs phi/theta
                tResolution=vxd_endcap_digi_args["ResolutionT"],
                Threshold=500.0,  # initial guess for ARCADIA-like sensors
                ThresholdSmearing=50.0,  # 10% of threshold
                OutputLevel=INFO,
                DebugHistos=False,
                DebugFileName="Debug_VTXEndcapDigitizer.root",
            )

            SiWrBarrelDigitizer = VTXdigitizerDetailed(
                "SiWrBarrelDigitizer",
                inputSimHits="SiWrBCollection",
                outputDigiHits="SiWrBDigis",
                outputSimDigiAssociation="SiWrBSimDigiLinks",
                detectorName="SiWrB",
                PixSizePhi=siWrBarrelPitch_x,  # FIXME check x/y vs phi/theta
                PixSizeTheta=siWrBarrelPitch_y,  # FIXME check x/y vs phi/theta
                tResolution=siWr_barrel_digi_args["ResolutionT"],
                Threshold=500.0,  # number used in the past for beam background studies
                ThresholdSmearing=50.0,  # 10% of threshold
                OutputLevel=INFO,
                DebugHistos=False,
                DebugFileName="Debug_SiWrBarrelDigitizer.root",
            )

            SiWrEndcapDigitizer = VTXdigitizerDetailed(
                "SiWrEndcapDigitizer",
                inputSimHits="SiWrDCollection",
                outputDigiHits="SiWrDDigis",
                outputSimDigiAssociation="SiWrDSimDigiLinks",
                detectorName="SiWrD",
                PixSizePhi=siWrDisksPitch_x,  # FIXME check x/y vs phi/theta
                PixSizeTheta=siWrDisksPitch_y,  # FIXME check x/y vs phi/theta
                tResolution=siWr_endcap_digi_args["ResolutionT"],
                Threshold=500.0,  # number used in the past for beam background studies
                ThresholdSmearing=50.0,  # 10% of threshold
                OutputLevel=INFO,
                DebugHistos=False,
                DebugFileName="Debug_SiWrEndcapDigitizer.root",
            )

            TopAlg += [ VXDBarrelDigitizer ]
            TopAlg += [ VXDEndcapDigitizer ]
            TopAlg += [ SiWrBarrelDigitizer ]
            TopAlg += [ SiWrEndcapDigitizer ]

        from Configurables import UniqueIDGenSvc
        ExtSvc += [UniqueIDGenSvc("uidSvc")]

        from Configurables import WireTrackerDigi_v01
        wire_digi_kwargs = dict(
            InputSimHitCollection=[wire_tracker.hit_collection],
            OutputDigihitCollection=[wire_tracker.digi_collection],
            OutputLinkCollection=[wire_tracker.sim_digi_links],
            DCH_name=wire_tracker.dchi_name,
            zResolution_mm = 30.,               # in mm
            xyResolution_mm = 0.1,              # in mm
            Deadtime_ns = 400.0,                # in ns
            GasType=0,                          # 0: He(90%)-Isobutane(10%), 1: pure He, 2: Ar(50%)-Ethane(50%), 3: pure Ar
            ReadoutWindowStartTime_ns=1.0,      # in ns (taking into account time of flight, drift, and signal travel)
            ReadoutWindowDuration_ns=wire_tracker.readoutWindowDuration_ns,     # in ns
            DriftVelocity_um_per_ns=-1.0,       # in um/ns, if negative, automatically chosen based on GasType
            SignalVelocity_mm_per_ns=200.0,     # in mm/ns (Default: 2/3 of the speed of light)
            isSTT=wire_tracker.is_stt,
            OutputLevel=INFO,
        )
        wire_digitizer = WireTrackerDigi_v01(wire_tracker.digi_algo_name, **wire_digi_kwargs)
        TopAlg += [wire_digitizer]

    if runConformalTracking:
        conformalTracks = "ConformalSiTracks"  # output tracks of conformal tracking
        from Configurables import ConformalTracking
        conformalTracking = ConformalTracking("ConformalTracking",
                                              TrackerHitCollectionNames=["VTXBDigis", "VTXDDigis", "SiWrBDigis", "SiWrDDigis"],
                                              RelationsNames=["VTXBSimDigiLinks", "VTXDSimDigiLinks", "SiWrBSimDigiLinks", "SiWrDSimDigiLinks"],
                                              MCParticleCollectionName=["MCParticles"],
                                              SiTrackCollectionName=conformalTracks,
                                              MainTrackerHitCollectionNames=[],
                                              VertexBarrelHitCollectionNames=["VTXBDigis"],
                                              VertexEndcapHitCollectionNames=["VTXDDigis"],
                                              DebugPlots=True,
                                              DebugTiming=False,
                                              # tracks with fewer hits than this after the fit are also fitted in the
                                              # opposite direction, and the fit with more hits is kept: an inside-out fit
                                              # can lose the Si wrapper hit when its prediction falls outside the sensor.
                                              # With 6, barrel tracks with all their hits (5 vertex + 1 Si wrapper) are
                                              # not refitted; larger values give the same tracks for more CPU time
                                              MaxHitInvertedFit=6,
                                              # the following parameters have not yet been tuned to ALLEGRO
                                              MinClustersOnTrackAfterFit=3,
                                              RetryTooManyTracks=False,
                                              SortTreeResults=True,
                                              ThetaRange=0.05,
                                              TooManyTracks=100000,
                                              trackPurity=0.7,
                                              ECalBarrelFaceSystemID=IDs["ECAL_Barrel"],
                                              ECalEndcapFaceSystemID=IDs["ECAL_Endcap"],
                                              OutputLevel=INFO)

        # the following parameters have not yet been tuned to ALLEGRO
        parameters = {
            "SiliconTracking": {
                "collections": ["VTXBDigis","VTXDDigis","SiWrBDigis","SiWrDDigis"],
                "params": {
                    "MaxCellAngle": 0.01,
                    "MaxCellAngleRZ": 0.01,
                    "Chi2Cut": 100,
                    "MinClustersOnTrack": 3,
                    "MaxDistance": 0.05,
                    "SlopeZRange": 10.0,
                    "HighPTCut": 10.0,
                },
                "flags": ["HighPTFit", "VertexToTracker"],
                "functions": ["CombineCollections", "BuildNewTracks"],
            },
            # attach the Si wrapper hits to the tracks built in the previous step: a candidate that includes the
            # wrapper hit often fails the chi2 selection of the previous step, since the conformal fit does not
            # account for the multiple scattering between the vertex detector and the wrapper
            "SiWrapperExtension": {
                "collections": ["SiWrBDigis", "SiWrDDigis"],
                "params": {
                    "MaxCellAngle": 0.1,
                    "MaxCellAngleRZ": 0.1,
                    "Chi2Cut": 2000,
                    "MinClustersOnTrack": 3,
                    "MaxDistance": 0.05,
                    "SlopeZRange": 10.0,
                    "HighPTCut": 1.0,
                },
                "flags": ["HighPTFit", "VertexToTracker"],
                "functions": ["CombineCollections", "ExtendTracks"],
            },
        }

        from conformal_tracking_utils import configure_conformal_tracking_steps
        configure_conformal_tracking_steps(conformalTracking, parameters)
        TopAlg += [conformalTracking]

        saveGaudiHists = True

    if runTrkFinder:
        # Run consistency checks first
        if not runTrkHitDigitization:
            raise RuntimeError("To run the track finder, the tracker hits digitization must be enabled.")
        if siDigitizer == "vtxdigitizer":
            raise RuntimeError("The track finder does not support VTXdigitizer digitization of silicon detector hits.")

        # Load the GGTF, following example from:
        # k4RecTracker/Tracking/test/testTrackFinder/runTestTrackFinder.py
        from Configurables import GGTFTrackFinder

        modelPath = dataFolder + "SimpleGatrIDEAv3o1.onnx"   #FIXME: update to ALLEGRO-trained model when available

        # using default parameters for now
        tbeta = 0.6     # tbeta clustering parameter
        td = 0.3        # td clustering parameter

        trackFinder = GGTFTrackFinder(
            "GGTFTrackFinder",
            InputPlanarHitCollections=["VTXBDigis", "VTXDDigis", "SiWrDDigis", "SiWrBDigis"],
            InputWireHitCollections=[wire_tracker.digi_collection],
            OutputTracksGGTF=["PrefitTracks"],
            ModelPath=modelPath,
            EmbeddingCoordinates=3,
            Tbeta=tbeta,
            Td=td,
            OutputLevel=INFO,
        )
        TopAlg += [trackFinder]

    if runTrkFitter:

        # Track fitter using Genfit2, following example from
        # k4RecTracker/Tracking/test/testTrackFitter/runTestTrackFitter.py
        from Configurables import GenfitTrackFitter

        trk_fitter_kwargs = dict(
            InputTracks=["PrefitTracks"],
            OutputFittedTracks=["FittedTracks"],
            OutputFittedTracksWithFilteredHits=["FittedTracksWithFilteredHits"],
            RunSingleEvaluation = True,
            UseBrems = True,
            BetaInit = 100,
            BetaFinal = 0.1,
            BetaSteps = 15,
            InitializationType = 1,
            SkipTrackOrdering = False,
            FilterTrackHits = True,
            WireTrackerName = wire_tracker.dchi_name,
            OutputLevel=INFO,
        )
        trackFitter = GenfitTrackFitter("GenfitTrackFitter", **trk_fitter_kwargs)
        TopAlg += [trackFitter]

    if runTrkValidation and runTrkFitter:
        # validation of the tracks of GGTF + GenFit
        # perfect track fitting
        from Configurables import PerfectTrackFinder, GenfitTrackFitter
        perfect_finder = PerfectTrackFinder(
            "PerfectTrackFinder",
            InputMCParticles=["MCParticles"],
            InputPlanarHitCollections=["VTXBSimDigiLinks","VTXDSimDigiLinks","SiWrBSimDigiLinks","SiWrDSimDigiLinks"],
            InputWireHitCollections=[wire_tracker.sim_digi_links],
            OutputPerfectTracks=["PerfectPrefitTracks"],
            OutputLevel=INFO
        )
        perf_fitter_kwargs = dict(
            InputTracks=["PerfectPrefitTracks"],
            OutputFittedTracks=["PerfectFittedTracks"],
            OutputFittedTracksWithFilteredHits=["PerfectFittedTracksWithFilteredHits"],
            OutputFittedHits=["PerfectFittedHits"],
            RunSingleEvaluation=True,
            UseBrems=True,
            BetaInit=100.0,
            BetaFinal=0.1,
            BetaSteps=15,
            InitializationType=1,
            SkipTrackOrdering=False,
            FilterTrackHits=True,
            WireTrackerName=wire_tracker.dchi_name,
            OutputLevel=INFO
        )
        perfect_fitter = GenfitTrackFitter("PerfectTrackFitter", **perf_fitter_kwargs)

        TopAlg += [perfect_finder, perfect_fitter]

        from Configurables import TrackingValidation
        outputFileValid = ioOutputFile(outputfile).replace(".root", "_trkval.root")
        trackValidation = TrackingValidation(
            "TrackingValidation",
            OutputFile=outputFileValid,
            Mode=0,
            Bz=2.0,
            RefPointX=0.0,
            RefPointY=0.0,
            RefPointZ=0.0,
            DoPerfectFit=1,
            FinderEfficiencyDefinition=1,
            FinderPurityThreshold=0.75,
            MCParticles=["MCParticles"],
            HitSimLinks=["VTXBSimDigiLinks","VTXDSimDigiLinks","SiWrBSimDigiLinks","SiWrDSimDigiLinks",wire_tracker.sim_digi_links],
            FinderTracks=["PrefitTracks"],
            FittedTracks=["FittedTracks"],
            PerfectFittedTracks=["PerfectFittedTracks"],
            OutputLevel=INFO)
        TopAlg += [trackValidation]

    if runTrkValidation and runConformalTracking:
        # validation of the tracks of conformal tracking, which uses only the silicon detectors. The reference
        # perfect tracks are made by truth tracking: the digitised silicon hits are assigned to the particles with the
        # MC truth links (perfect pattern recognition), and fitted with the same fitter as conformal tracking
        # (DDKalTest), so that the comparison with them isolates the effect of the pattern recognition
        from Configurables import TruthTrackFinder
        siHitSimLinks = ["VTXBSimDigiLinks", "VTXDSimDigiLinks", "SiWrBSimDigiLinks", "SiWrDSimDigiLinks"]
        truthTrackFinder = TruthTrackFinder(
            "TruthTrackFinder",
            TrackerHitCollectionNames=["VTXBDigis", "VTXDDigis", "SiWrBDigis", "SiWrDDigis"],
            SimTrackerHitRelCollectionNames=siHitSimLinks,
            MCParticleCollectionName=["MCParticles"],
            SiTrackCollectionName="TruthSiTracks",
            SiTrackRelationCollectionName="TruthSiTrackMCParticleLinks",
            UseTruthInPrefit=False,
            FitForward=True,
            OutputLevel=WARNING  # at INFO level it prints a message for every particle without hits
        )
        TopAlg += [truthTrackFinder]

        # the tracks of conformal tracking are already fitted (track state AtIP): they are used both as finder and as
        # fitted tracks
        from Configurables import TrackingValidation
        outputFileValidConformal = ioOutputFile(outputfile).replace(".root", "_trkval_conformal.root")
        conformalTrackValidation = TrackingValidation(
            "ConformalTrackingValidation",
            OutputFile=outputFileValidConformal,
            Mode=0,
            Bz=2.0,
            RefPointX=0.0,
            RefPointY=0.0,
            RefPointZ=0.0,
            DoPerfectFit=1,
            FinderEfficiencyDefinition=1,
            FinderPurityThreshold=0.75,
            MCParticles=["MCParticles"],
            HitSimLinks=siHitSimLinks,
            FinderTracks=[conformalTracks],
            FittedTracks=[conformalTracks],
            PerfectFittedTracks=["TruthSiTracks"],
            OutputLevel=INFO)
        TopAlg += [conformalTrackValidation]

    # Calorimeter digitization (merging hits into cells, EM scale calibration via sampling fractions)

    # - ECAL readouts
    ecalBarrelReadoutName = "ECalBarrelModuleThetaMerged"      # barrel, original segmentation (baseline)
    ecalBarrelReadoutName2 = "ECalBarrelModuleThetaMerged2"    # barrel, after re-segmentation (for optimisation studies)
    ecalEndcapReadoutName = "ECalEndcapTurbine"                # endcap, turbine-like (baseline)
    # - HCAL readouts
    if runHCal:
        hcalBarrelReadoutName = "HCalBarrelReadout"            # barrel, original segmentation (phi-theta)
        # hcalBarrelReadoutName = "HCalBarrelReadoutPhiRow"    # barrel, alternative segmentation (phi-row)
        hcalEndcapReadoutName = "HCalEndcapReadout"            # endcap, original segmentation
    else:
        hcalBarrelReadoutName = ""
        hcalEndcapReadoutName = ""

    # - Configure geometry tools and indexing service.
    geotools = []
    from Configurables import TubeLayerModuleThetaCaloTool
    ecalBarrelGeometryTool = TubeLayerModuleThetaCaloTool("ecalBarrelGeometryTool",
                                                          readoutName=ecalBarrelReadoutName,
                                                          activeVolumeName="LAr_sensitive",
                                                          activeFieldName="layer",
                                                          activeVolumesNumber=ecalBarrelLayers,
                                                          fieldNames=["system"],
                                                          fieldValues=[IDs["ECAL_Barrel"]],
                                                          OutputLevel=INFO)
    geotools += [ecalBarrelGeometryTool]

    from Configurables import TurbineEndcapCaloTool
    ecalEndcapGeometryTool = TurbineEndcapCaloTool ("ecalEndcapGeometryTool",
                                                    readoutName=ecalEndcapReadoutName)
    geotools += [ecalEndcapGeometryTool]

    if runHCal:
        from Configurables import HCalPhiThetaCaloTool
        hcalBarrelGeometryTool = HCalPhiThetaCaloTool ("hcalBarrelGeometryTool",
                                                       readoutName=hcalBarrelReadoutName)
        geotools += [hcalBarrelGeometryTool]
        hcalEndcapGeometryTool = HCalPhiThetaCaloTool ("hcalEndcapGeometryTool",
                                                       readoutName=hcalEndcapReadoutName)
        geotools += [hcalEndcapGeometryTool]


    from Configurables import k4__recCalo__CaloCellIndexerSvc
    ExtSvc += [k4__recCalo__CaloCellIndexerSvc (GeoTools = geotools)]


    # - EM scale calibration (sampling fraction)
    from Configurables import CalibrateInLayersTool
    #   * ECAL barrel
    calibEcalBarrel = CalibrateInLayersTool("CalibrateECalBarrel",
                                            samplingFraction=ecalBarrelSamplingFraction,
                                            readoutName=ecalBarrelReadoutName,
                                            layerFieldName="layer")
    #   * ECAL endcap
    calibEcalEndcap = CalibrateInLayersTool("CalibrateECalEndcap",
                                            samplingFraction=ecalEndcapSamplingFraction,
                                            readoutName=ecalEndcapReadoutName,
                                            layerFieldName="layer")

    if runHCal:
        from Configurables import CalibrateCaloHitsTool
        # HCAL barrel
        calibHCalBarrel = CalibrateCaloHitsTool(
            "CalibrateHCalBarrel", invSamplingFraction="29.4202")
        # HCAL endcap
        calibHCalEndcap = CalibrateCaloHitsTool(
            "CalibrateHCalEndcap", invSamplingFraction="29.4202")  # FIXME: to be updated for ddsim

    # - cell positioning tools
    from Configurables import CellPositionsECalBarrelModuleThetaSegTool
    cellPositionEcalBarrelTool = CellPositionsECalBarrelModuleThetaSegTool(
        "CellPositionsECalBarrel",
        readoutName=ecalBarrelReadoutName,
        OutputLevel=INFO
    )
    # the noise tool needs the positioning tool, but if I reuse the previous one the code crashes..
    cellPositionEcalBarrelToolForNoise = CellPositionsECalBarrelModuleThetaSegTool(
        "CellPositionsECalBarrelForNoise",
        readoutName=ecalBarrelReadoutName,
        OutputLevel=INFO
    )
    if resegmentECalBarrel:
        cellPositionEcalBarrelTool2 = CellPositionsECalBarrelModuleThetaSegTool(
            "CellPositionsECalBarrel2",
            readoutName=ecalBarrelReadoutName2,
            OutputLevel=INFO
        )

    from Configurables import CellPositionsECalEndcapTurbineSegTool
    cellPositionEcalEndcapTool = CellPositionsECalEndcapTurbineSegTool(
        "CellPositionsECalEndcap",
        readoutName=ecalEndcapReadoutName,
        OutputLevel=INFO
    )
    cellPositionEcalEndcapToolForNoise = CellPositionsECalEndcapTurbineSegTool(
        "CellPositionsECalEndcapForNoise",
        readoutName=ecalEndcapReadoutName,
        OutputLevel=INFO
    )

    if runHCal:
        from Configurables import CellPositionsHCalPhiThetaSegTool
        cellPositionHCalBarrelTool = CellPositionsHCalPhiThetaSegTool(
            "CellPositionsHCalBarrel",
            readoutName=hcalBarrelReadoutName,
            detectorName="HCalBarrel",
            OutputLevel=INFO
        )
        cellPositionHCalEndcapTool = CellPositionsHCalPhiThetaSegTool(
            "CellPositionsHCalEndcap",
            readoutName=hcalEndcapReadoutName,
            detectorName="HCalThreePartsEndcap",
            numLayersHCalThreeParts=[6, 9, 22],
            OutputLevel=INFO
        )

    # - crosstalk tool
    if addCrosstalk:
        from Configurables import ReadCaloCrosstalkMap
        # read the crosstalk map
        readCrosstalkMap = ReadCaloCrosstalkMap("ReadCrosstalkMap",
                                                fileName=dataFolder+"xtalk_neighbours_map_ecalB_thetamodulemerged.root",
                                                OutputLevel=INFO)
    else:
        readCrosstalkMap = None

    # - noise tool
    if addNoise:
        ecalBarrelNoisePath = dataFolder + "elecNoise_ecalbarrel.root"
        ecalBarrelNoiseRMSHistName = "h_elecNoise_fcc_"
        from Configurables import NoiseCaloCellsFromFileBarrelTool
        ecalBarrelNoiseTool = NoiseCaloCellsFromFileBarrelTool(
            "ecalBarrelNoiseTool",
            cellPositionsTool=cellPositionEcalBarrelToolForNoise,
            readoutName=ecalBarrelReadoutName,
            noiseFileName=ecalBarrelNoisePath,
            elecNoiseRMSHistoName=ecalBarrelNoiseRMSHistName,
            setNoiseOffset=False,
            activeFieldName="layer",
            addPileup=False,
            filterNoiseThreshold=filterNoiseThreshold,
            useAbsInFilter=True,
            numHistograms=ecalBarrelLayers,
            scaleFactor=1 / 1000.,  # MeV to GeV
            OutputLevel=INFO
        )


        ecalEndcapNoisePath = dataFolder + "elecNoise_ecalendcap.root"
        ecalEndcapNoiseRMSHistName = "noise_endcap_wheel"
        from Configurables import NoiseCaloCellsFromFileTurbineEndcapTool
        ecalEndcapNoiseTool = NoiseCaloCellsFromFileTurbineEndcapTool("ecalEndcapNoiseTool",
                                                                      cellPositionsTool=cellPositionEcalEndcapToolForNoise,
                                                                      readoutName=ecalEndcapReadoutName,
                                                                      noiseFileName=ecalEndcapNoisePath,
                                                                      elecNoiseRMSHistoName=ecalEndcapNoiseRMSHistName,
                                                                      setNoiseOffset=False,
                                                                      activeFieldName="wheel",
                                                                      addPileup=False,
                                                                      filterNoiseThreshold=filterNoiseThreshold,
                                                                      useAbsInFilter=True,
                                                                      numHistograms=ecalEndcapWheels,  # 3 wheels
                                                                      scaleFactor=1 / 1000.,  # MeV to GeV
                                                                      OutputLevel=INFO)

    else:
        ecalBarrelNoiseTool = None
        ecalBarrelGeometryTool = None
        ecalEndcapNoiseTool = None
        ecalEndcapGeometryTool = None

    # Create cells in ECal barrel (calibrated and positioned - optionally with xtalk and noise added)
    # from uncalibrated cells (+cellID info) from ddsim
    ecalBarrelPositionedCellsName = ecalBarrelReadoutName + "Positioned"
    ecalBarrelLinks = ecalBarrelPositionedCellsName + "SimCaloHitLinks"
    from Configurables import CreatePositionedCaloCells
    createEcalBarrelCells = CreatePositionedCaloCells("CreatePositionedECalBarrelCells",
                                                      doCellCalibration=True,
                                                      calibTool=calibEcalBarrel,
                                                      positionsTool=cellPositionEcalBarrelTool,
                                                      addCrosstalk=addCrosstalk,
                                                      crosstalkTool=readCrosstalkMap,
                                                      addCellNoise=False,
                                                      filterCellNoise=False,
                                                      noiseTool=None,
                                                      geometryTool=ecalBarrelGeometryTool,
                                                      OutputLevel=INFO,
                                                      hits=ecalBarrelReadoutName,
                                                      cells=ecalBarrelPositionedCellsName,
                                                      links=ecalBarrelLinks
                                                      )
    TopAlg += [createEcalBarrelCells]

    # -  now, if we want to also save cells with coarser granularity:
    if resegmentECalBarrel:
        # rewrite the cellId using the merged theta-module segmentation
        # (merging several modules and severla theta readout cells).
        # Add noise at this step if you derived the noise already assuming merged cells
        # Step a: compute new cellID of cells based on new readout
        # (merged module-theta segmentation with variable merging vs layer)
        from Configurables import RedoSegmentation
        resegmentEcalBarrelTool = RedoSegmentation("ReSegmentationEcal",
                                                   # old bitfield (readout)
                                                   oldReadoutName=ecalBarrelReadoutName,
                                                   # specify which fields are going to be altered (deleted/rewritten)
                                                   oldSegmentationIds=["module", "theta"],
                                                   # new bitfield (readout), with new segmentation (merged modules and theta cells)
                                                   newReadoutName=ecalBarrelReadoutName2,
                                                   OutputLevel=INFO,
                                                   debugPrint=200,
                                                   inhits=ecalBarrelPositionedCellsName,
                                                   outhits="ECalBarrelCellsMerged")

        # Step b: merge new cells with same cellID together
        # do not apply cell calibration again since cells were already
        # calibrated in Step 1
        # noise and xtalk off assuming they were applied earlier
        ecalBarrelPositionedCellsName2 = ecalBarrelReadoutName2 + "Positioned"
        ecalBarrelLinks2 = ecalBarrelPositionedCellsName2 + "SimCaloHitLinks"
        createEcalBarrelCells2 = CreatePositionedCaloCells("CreatePositionedECalBarrelCells2",
                                                           doCellCalibration=False,
                                                           positionsTool=cellPositionEcalBarrelTool2,
                                                           calibTool=None,
                                                           crosstalkTool=None,
                                                           addCrosstalk=False,
                                                           addCellNoise=False,
                                                           filterCellNoise=False,
                                                           OutputLevel=INFO,
                                                           hits="ECalBarrelCellsMerged",
                                                           cells=ecalBarrelPositionedCellsName2,
                                                           links=ecalBarrelLinks2)
        TopAlg += [
            resegmentEcalBarrelTool,
            createEcalBarrelCells2,
        ]

    # Create cells in ECal endcap (needed if one wants to apply cell calibration,
    # which is not performed by ddsim)
    ecalEndcapPositionedCellsName = ecalEndcapReadoutName + "Positioned"
    ecalEndcapLinks = ecalEndcapPositionedCellsName + "SimCaloHitLinks"
    createEcalEndcapCells = CreatePositionedCaloCells("CreatePositionedECalEndcapCells",
                                                      doCellCalibration=True,
                                                      positionsTool=cellPositionEcalEndcapTool,
                                                      calibTool=calibEcalEndcap,
                                                      crosstalkTool=None,
                                                      addCrosstalk=False,
                                                      addCellNoise=False,
                                                      filterCellNoise=False,
                                                      OutputLevel=INFO,
                                                      hits=ecalEndcapReadoutName,
                                                      cells=ecalEndcapPositionedCellsName,
                                                      links=ecalEndcapLinks)
    TopAlg += [createEcalEndcapCells]

    if addNoise:
        # ecal barrel cells with noise not filtered
        ecalBarrelCellsNoiseLinks = ecalBarrelPositionedCellsName + "WithNoise" + "SimCaloHitLinks"
        createEcalBarrelCellsNoise = CreatePositionedCaloCells("CreatePositionedECalBarrelCellsWithNoise",
                                                               doCellCalibration=True,
                                                               calibTool=calibEcalBarrel,
                                                               positionsTool=cellPositionEcalBarrelTool,
                                                               addCrosstalk=addCrosstalk,
                                                               crosstalkTool=readCrosstalkMap,
                                                               addCellNoise=True,
                                                               filterCellNoise=False,
                                                               noiseTool=ecalBarrelNoiseTool,
                                                               geometryTool=ecalBarrelGeometryTool,
                                                               OutputLevel=INFO,
                                                               hits=ecalBarrelReadoutName,
                                                               cells=ecalBarrelPositionedCellsName + "WithNoise",
                                                               links=ecalBarrelCellsNoiseLinks)
        TopAlg += [createEcalBarrelCellsNoise]

        # ecal barrel cells with noise filtered
        ecalBarrelCellsNoiseFilteredLinks = ecalBarrelPositionedCellsName + "WithNoiseFiltered" + "SimCaloHitLinks"
        createEcalBarrelCellsNoiseFiltered = CreatePositionedCaloCells("CreatePositionedECalBarrelCellsWithNoiseFiltered",
                                                                       doCellCalibration=True,
                                                                       calibTool=calibEcalBarrel,
                                                                       positionsTool=cellPositionEcalBarrelTool,
                                                                       addCrosstalk=addCrosstalk,
                                                                       crosstalkTool=readCrosstalkMap,
                                                                       addCellNoise=True,
                                                                       filterCellNoise=True,
                                                                       noiseTool=ecalBarrelNoiseTool,
                                                                       geometryTool=ecalBarrelGeometryTool,
                                                                       OutputLevel=INFO,
                                                                       hits=ecalBarrelReadoutName,  # uncalibrated & unpositioned cells without noise
                                                                       cells=ecalBarrelPositionedCellsName + "WithNoiseFiltered",
                                                                       links=ecalBarrelCellsNoiseFilteredLinks
                                                                       )
        TopAlg += [createEcalBarrelCellsNoiseFiltered]

        # ecal endcap cells with noise not filtered
        ecalEndcapCellsNoiseLinks = ecalEndcapPositionedCellsName + "WithNoise" + "SimCaloHitLinks"
        createEcalEndcapCellsNoise = CreatePositionedCaloCells("CreatePositionedECalEndcapCellsWithNoise",
                                                               doCellCalibration=True,
                                                               calibTool=calibEcalEndcap,
                                                               positionsTool=cellPositionEcalEndcapTool,
                                                               addCrosstalk=False,
                                                               crosstalkTool=None,
                                                               addCellNoise=True,
                                                               filterCellNoise=False,
                                                               noiseTool=ecalEndcapNoiseTool,
                                                               geometryTool=ecalEndcapGeometryTool,
                                                               OutputLevel=INFO,
                                                               hits=ecalEndcapReadoutName,
                                                               cells=ecalEndcapPositionedCellsName + "WithNoise",
                                                               links=ecalEndcapCellsNoiseLinks)
        TopAlg += [createEcalEndcapCellsNoise]

        # ecal endcap cells with noise filtered
        ecalEndcapCellsNoiseFilteredLinks = ecalEndcapPositionedCellsName + "WithNoiseFiltered" + "SimCaloHitLinks"
        createEcalEndcapCellsNoiseFiltered = CreatePositionedCaloCells("CreatePositionedECalEndcapCellsWithNoiseFiltered",
                                                                       doCellCalibration=True,
                                                                       calibTool=calibEcalEndcap,
                                                                       positionsTool=cellPositionEcalEndcapTool,
                                                                       addCrosstalk=False,
                                                                       crosstalkTool=None,
                                                                       addCellNoise=True,
                                                                       filterCellNoise=True,
                                                                       noiseTool=ecalEndcapNoiseTool,
                                                                       geometryTool=ecalEndcapGeometryTool,
                                                                       OutputLevel=INFO,
                                                                       hits=ecalEndcapReadoutName,  # uncalibrated & unpositioned cells without noise
                                                                       cells=ecalEndcapPositionedCellsName + "WithNoiseFiltered",
                                                                       links=ecalEndcapCellsNoiseFilteredLinks
                                                                       )
        TopAlg += [createEcalEndcapCellsNoiseFiltered]

    if runHCal:
        # Apply calibration and positioning to cells in HCal barrel
        hcalBarrelPositionedCellsName = hcalBarrelReadoutName + "Positioned"
        hcalBarrelLinks = hcalBarrelPositionedCellsName + "SimCaloHitLinks"
        createHCalBarrelCells = CreatePositionedCaloCells("CreatePositionedHCalBarrelCells",
                                                          doCellCalibration=True,
                                                          calibTool=calibHCalBarrel,
                                                          positionsTool=cellPositionHCalBarrelTool,
                                                          addCellNoise=False,
                                                          filterCellNoise=False,
                                                          hits=hcalBarrelReadoutName,
                                                          cells=hcalBarrelPositionedCellsName,
                                                          links=hcalBarrelLinks,
                                                          OutputLevel=INFO)
        TopAlg += [createHCalBarrelCells]

        # Apply calibration and positioning to cells in HCal endcap
        hcalEndcapPositionedCellsName = hcalEndcapReadoutName + "Positioned"
        hcalEndcapLinks = hcalEndcapPositionedCellsName + "SimCaloHitLinks"
        createHCalEndcapCells = CreatePositionedCaloCells("CreatePositionedHCalEndcapCells",
                                                          doCellCalibration=True,
                                                          calibTool=calibHCalEndcap,
                                                          addCellNoise=False,
                                                          filterCellNoise=False,
                                                          positionsTool=cellPositionHCalEndcapTool,
                                                          OutputLevel=INFO,
                                                          hits=hcalEndcapReadoutName,
                                                          cells=hcalEndcapPositionedCellsName,
                                                          links=hcalEndcapLinks)
        TopAlg += [createHCalEndcapCells]


    # Muon cells [add longitudinal segmentation to detector?]
    # We use the calo digitizer since Pandora and MLPF expect muon hits to be caloHits
    if runMuon:
        from Configurables import CellPositionsSimpleCylinderPhiThetaSegTool
        muonBarrelReadoutName = "MuonTaggerBarrelPhiTheta"
        muonBarrelPositionedCellsName = muonBarrelReadoutName + "Positioned"
        muonBarrelLinks = muonBarrelPositionedCellsName + "SimCaloHitLinks"
        cellPositionMuonBarrelTool = CellPositionsSimpleCylinderPhiThetaSegTool(
            "CellPositionsMuonBarrel",
            detectorName="MuonTaggerBarrel",
            readoutName=muonBarrelReadoutName,
            OutputLevel=INFO
        )

        from Configurables import NoiseCaloCellsFlatTool
        MuonBarrelNoiseTool = NoiseCaloCellsFlatTool("MuonBarrelNoiseTool",
                                                     cellNoiseRMS=0.0005,  # in GeV
                                                     filterNoiseThreshold=3,
                                                     OutputLevel=INFO)
        createMuonBarrelCells = CreatePositionedCaloCells("CreatePositionedMuonBarrelCells",
                                                          positionsTool=cellPositionMuonBarrelTool,
                                                          doCellCalibration=False,
                                                          # calibTool=None,
                                                          addCrosstalk=False,
                                                          # crosstalkTool=None
                                                          addCellNoise=False,
                                                          # filterCellNoise=False,
                                                          # noiseTool=None,
                                                          filterCellNoise=True,
                                                          noiseTool=MuonBarrelNoiseTool,
                                                          geometryTool=None,
                                                          OutputLevel=INFO,
                                                          hits=muonBarrelReadoutName,
                                                          cells=muonBarrelPositionedCellsName,
                                                          links=muonBarrelLinks
                                                          )
        TopAlg += [createMuonBarrelCells]

        muonEndcapReadoutName = "MuonTaggerEndcapPhiTheta"
        muonEndcapPositionedCellsName = muonEndcapReadoutName + "Positioned"
        muonEndcapLinks = muonEndcapPositionedCellsName + "SimCaloHitLinks"
        cellPositionMuonEndcapTool = CellPositionsSimpleCylinderPhiThetaSegTool(
            "CellPositionsMuonEndcap",
            detectorName="MuonTaggerEndcap",
            readoutName=muonEndcapReadoutName,
            OutputLevel=INFO
        )
        createMuonEndcapCells = CreatePositionedCaloCells("CreatePositionedMuonEndcapCells",
                                                          positionsTool=cellPositionMuonEndcapTool,
                                                          doCellCalibration=False,
                                                          # calibTool=None,
                                                          addCrosstalk=False,
                                                          # crosstalkTool=None
                                                          addCellNoise=False,
                                                          filterCellNoise=False,
                                                          noiseTool=None,
                                                          geometryTool=None,
                                                          OutputLevel=INFO,
                                                          hits=muonEndcapReadoutName,
                                                          cells=muonEndcapPositionedCellsName,
                                                          links=muonEndcapLinks
                                                          )
        TopAlg += [createMuonEndcapCells]
    else:
        muonBarrelReadoutName = ""
        muonEndcapReadoutName = ""
        muonBarrelPositionedCellsName = ""
        muonEndcapPositionedCellsName = ""
        muonBarrelLinks = ""
        muonEndcapLinks = ""

    cfg = SimpleNamespace(
        IDs=IDs,
        ecalBarrelLayers=ecalBarrelLayers,
        ecalEndcapLayers=ecalEndcapLayers,
        hcalBarrelLayers=hcalBarrelLayers,
        ecalBarrelThetaWeights=ecalBarrelThetaWeights,
        ecalBarrelUpstreamParameters=ecalBarrelUpstreamParameters,
        ecalBarrelDownstreamParameters=ecalBarrelDownstreamParameters,
        dataFolder=dataFolder,
        doCreateClusterCellCollection=doCreateClusterCellCollection,
        logEWeightInPhotonID=logEWeightInPhotonID,
    )

    if doSWClustering:
        # SW ECAL barrel clusters
        EMBCaloClusterInputs = {"ECAL_Barrel": ecalBarrelPositionedCellsName}
        EMBCaloClusterReadouts = {"ECAL_Barrel": ecalBarrelReadoutName}
        setupSWClusters(EMBCaloClusterInputs,
                        EMBCaloClusterReadouts,
                        "EMBCaloClusters",
                        0.04,
                        applyUpDownstreamCorrections,
                        applyMVAClusterEnergyCalibration,
                        addShapeParameters,
                        addPi0RecoTool,
                        runPhotonIDTool,
                        runTRAPPISTTool,
                        TopAlg, outputSaveClusters, cfg,
                        recentrePositionWindow=recentrePositionWindow)

        # SW ECAL endcap clusters
        EMECCaloClusterInputs = {"ECAL_Endcap": ecalEndcapPositionedCellsName}
        EMECCaloClusterReadouts = {"ECAL_Endcap": ecalEndcapReadoutName}
        setupSWClusters(EMECCaloClusterInputs,
                        EMECCaloClusterReadouts,
                        "EMECCaloClusters",
                        0.04,
                        False,
                        False,
                        addShapeParameters,
                        False,
                        False,
                        False,
                        TopAlg, outputSaveClusters, cfg)

        # SW ECAL barrel and endcap clusters with noise
        if addNoise:
            EMBCaloClusterInputsWithNoise = {"ECAL_Barrel": ecalBarrelPositionedCellsName + "WithNoise" if filterNoiseThreshold < 0 else ecalBarrelPositionedCellsName + "WithNoiseFiltered"}
            setupSWClusters(EMBCaloClusterInputsWithNoise,
                            EMBCaloClusterReadouts,
                            "EMBCaloClustersWithNoise" if filterNoiseThreshold < 0 else "EMBCaloClustersWithNoiseFiltered",
                            0.1,  # large number of clusters with noise, consider raising to 0.3 if not looking at low-energy cluster reconstruction, or use filtered cells
                            applyUpDownstreamCorrections,
                            applyMVAClusterEnergyCalibration,
                            addShapeParameters,
                            addPi0RecoTool,
                            runPhotonIDTool,
                            runTRAPPISTTool,
                            TopAlg, outputSaveClusters, cfg,
                            recentrePositionWindow=recentrePositionWindow)

            EMECCaloClusterInputsWithNoise = {"ECAL_Endcap": ecalEndcapPositionedCellsName + "WithNoise" if filterNoiseThreshold < 0 else ecalEndcapPositionedCellsName + "WithNoiseFiltered"}
            setupSWClusters(EMECCaloClusterInputsWithNoise,
                            EMECCaloClusterReadouts,
                            "EMECCaloClustersWithNoise" if filterNoiseThreshold < 0 else "EMECCaloClustersWithNoiseFiltered",
                            0.1,  # large number of clusters with noise, consider raising to 0.3 if not looking at low-energy cluster reconstruction, or use filtered cells
                            False,
                            False,
                            addShapeParameters,
                            False,
                            False,
                            False,
                            TopAlg, outputSaveClusters, cfg)

        # ECAL + HCAL clusters
        if runHCal:
            CaloClusterInputs = {
                "ECAL_Barrel": ecalBarrelPositionedCellsName,
                "ECAL_Endcap": ecalEndcapPositionedCellsName,
                "HCAL_Barrel": hcalBarrelPositionedCellsName,
                "HCAL_Endcap": hcalEndcapPositionedCellsName,
            }
            CaloClusterReadouts = {
                "ECAL_Barrel": ecalBarrelReadoutName,
                "ECAL_Endcap": ecalEndcapReadoutName,
                "HCAL_Barrel": hcalBarrelReadoutName,
                "HCAL_Endcap": hcalEndcapReadoutName,
            }
            setupSWClusters(CaloClusterInputs,
                            CaloClusterReadouts,
                            "CaloClusters",
                            0.04,
                            False,
                            False,
                            addShapeParameters,
                            False,
                            False,
                            False,
                            TopAlg, outputSaveClusters, cfg)

        # experimental: MUON clusters
        if (runMuon):
            MuonCaloClusterInputs = {
                "Muon_Barrel": muonBarrelPositionedCellsName,
                "Muon_Endcap": muonEndcapPositionedCellsName,
            }
            MuonCaloClusterReadouts = {
                "Muon_Barrel": muonBarrelReadoutName,
                "Muon_Endcap": muonEndcapReadoutName,
            }
            setupSWClusters(MuonCaloClusterInputs,
                            MuonCaloClusterReadouts,
                            "MuonCaloClusters",
                            0.0,
                            False,
                            False,
                            False,
                            False,
                            False,
                            False,
                            TopAlg, outputSaveClusters, cfg, "MuonSize")

    if doTopoClustering:
        # ECAL barrel topoclusters
        EMBCaloTopoClusterInputs = {"ECAL_Barrel": ecalBarrelPositionedCellsName}
        EMBCaloTopoClusterReadouts = {"ECAL_Barrel": ecalBarrelReadoutName}
        setupTopoClusters(EMBCaloTopoClusterInputs,
                          EMBCaloTopoClusterReadouts,
                          "EMBCaloTopoClusters",
                          0.0,
                          dataFolder + "neighbours_map_ecalB_thetamodulemerged.root",
                          dataFolder + "cellNoise_map_electronicsNoiseLevel_ecalB_ECalBarrelModuleThetaMerged.root",
                          applyUpDownstreamCorrections,
                          applyMVAClusterEnergyCalibration,
                          addShapeParameters,
                          addPi0RecoTool,
                          runPhotonIDTool,
                          runTRAPPISTTool,
                          TopAlg, outputSaveClusters, cfg)

        # ECAL endcap topoclusters
        EMECCaloTopoClusterInputs = {"ECAL_Endcap": ecalEndcapPositionedCellsName}
        EMECCaloTopoClusterReadouts = {"ECAL_Endcap": ecalEndcapReadoutName}
        setupTopoClusters(EMECCaloTopoClusterInputs,
                          EMECCaloTopoClusterReadouts,
                          "EMECCaloTopoClusters",
                          0.0,
                          dataFolder + "neighbours_map_ecalE_turbine.root",
                          dataFolder + "cellNoise_map_endcapTurbine_electronicsNoiseLevel.root",
                          False,
                          False,
                          addShapeParameters,
                          False,
                          False,
                          False,
                          TopAlg, outputSaveClusters, cfg)

        # ECAL topoclusters with noise
        if addNoise:
            EMBCaloTopoClusterInputsWithNoise = {"ECAL_Barrel": ecalBarrelPositionedCellsName + "WithNoise" if filterNoiseThreshold < 0 else ecalBarrelPositionedCellsName + "WithNoiseFiltered"}
            setupTopoClusters(EMBCaloTopoClusterInputsWithNoise,
                              EMBCaloTopoClusterReadouts,
                              "EMBCaloTopoClustersWithNoise" if filterNoiseThreshold < 0 else "EMBCaloTopoClustersWithNoiseFiltered",
                              0.1,
                              dataFolder + "neighbours_map_ecalB_thetamodulemerged.root",
                              dataFolder + "cellNoise_map_electronicsNoiseLevel_ecalB_ECalBarrelModuleThetaMerged.root",
                              applyUpDownstreamCorrections,
                              applyMVAClusterEnergyCalibration,
                              addShapeParameters,
                              addPi0RecoTool,
                              runPhotonIDTool,
                              runTRAPPISTTool,
                              TopAlg, outputSaveClusters, cfg)

            EMECCaloTopoClusterInputsWithNoise = {"ECAL_Endcap": ecalEndcapPositionedCellsName + "WithNoise" if filterNoiseThreshold < 0 else ecalEndcapPositionedCellsName + "WithNoiseFiltered"}
            setupTopoClusters(EMECCaloTopoClusterInputsWithNoise,
                              EMECCaloTopoClusterReadouts,
                              "EMECCaloTopoClustersWithNoise" if filterNoiseThreshold < 0 else "EMECCaloTopoClustersWithNoiseFiltered",
                              0.1,
                              dataFolder + "neighbours_map_ecalE_turbine.root",
                              dataFolder + "cellNoise_map_endcapTurbine_electronicsNoiseLevel.root",
                              False,
                              False,
                              addShapeParameters,
                              False,
                              False,
                              False,
                              TopAlg, outputSaveClusters, cfg)

        # ECAL + HCAL
        if runHCal:
            CaloTopoClusterInputs = {
                "ECAL_Barrel": ecalBarrelPositionedCellsName,
                "ECAL_Endcap": ecalEndcapPositionedCellsName,
                "HCAL_Barrel": hcalBarrelPositionedCellsName,
                "HCAL_Endcap": hcalEndcapPositionedCellsName,
            }
            CaloTopoClusterReadouts = {
                "ECAL_Barrel": ecalBarrelReadoutName,
                "ECAL_Endcap": ecalEndcapReadoutName,
                "HCAL_Barrel": hcalBarrelReadoutName,
                "HCAL_Endcap": hcalEndcapReadoutName,
            }
            # note: the neighbour map links ecal and hcal barrels, and hcal barrel-endcap, but does not link (yet) the others
            setupTopoClusters(CaloTopoClusterInputs,
                              CaloTopoClusterReadouts,
                              "CaloTopoClusters",
                              0.0,
                              dataFolder + "neighbours_map_ecalB_thetamodulemerged_ecalE_turbine_hcalB_hcalEndcap_phitheta.root",
                              dataFolder + "cellNoise_map_electronicsNoiseLevel_ecalB_ECalBarrelModuleThetaMerged_ecalE_ECalEndcapTurbine_hcalB_HCalBarrelReadout_hcalE_HCalEndcapReadout.root",
                              False,
                              False,
                              addShapeParameters,
                              False,
                              False,
                              False,
                              TopAlg, outputSaveClusters, cfg)


    # Create CaloHit<->MCParticle links (needed for training datasets for MLPF)
    # Also store Cluster<->MCParticle links (for truth matching for efficiency and purity studies)
    from Configurables import CreateTruthLinks
    caloLinks = [ecalBarrelLinks, ecalEndcapLinks]
    if runHCal:
        caloLinks += [hcalBarrelLinks, hcalEndcapLinks]
    if runMuon:
        caloLinks += [muonBarrelLinks, muonEndcapLinks]
    createTruthLinks = CreateTruthLinks("CreateTruthLinks",
                                        cell_hit_links=caloLinks,
                                        mcparticles="MCParticles",
                                        clusters=outputSaveClusters,
                                        cell_mcparticle_links="CaloHitMCParticleLinks",
                                        cluster_mcparticle_links="ClusterMCParticleLinks",
                                        OutputLevel=INFO)
    TopAlg += [createTruthLinks]


    # Configure the output

    # drop the empty cells
    io_svc.outputCommands = ["keep *",
                             "drop emptyCaloCells"]

    # drop the uncalibrated cells
    if dropUncalibratedCells:
        io_svc.outputCommands.append("drop %s" % ecalBarrelReadoutName)
        io_svc.outputCommands.append("drop %s" % ecalBarrelReadoutName2)
        io_svc.outputCommands.append("drop %s" % ecalEndcapReadoutName)
        if runHCal:
            io_svc.outputCommands.append("drop %s" % hcalBarrelReadoutName)
            io_svc.outputCommands.append("drop %s" % hcalEndcapReadoutName)
        else:
            io_svc.outputCommands += ["drop HCal*"]

        # drop the intermediate ecal barrel cells in case of a resegmentation
        if resegmentECalBarrel:
            io_svc.outputCommands.append("drop ECalBarrelCellsMerged")

    # drop lumi, vertex, DCH, Muons (unless want to keep for event display)
    if dropLumiCalHits:
        io_svc.outputCommands.append("drop Lumi*")
    if dropVertexHits:
        io_svc.outputCommands.append("drop VertexBarrelCollection*")
        io_svc.outputCommands.append("drop VertexEndcapCollection*")
    if dropWireHits:
        io_svc.outputCommands.append("drop " + wire_tracker.drop_hits_command)
    if dropSiWrHits:
        io_svc.outputCommands.append("drop SiWrBCollection*")
        io_svc.outputCommands.append("drop SiWrDCollection*")
    if dropMuonHits:
        io_svc.outputCommands.append("drop MuonTagger*PhiThetaContributions")   # hits
        io_svc.outputCommands.append("drop MuonTagger*PhiTheta")                # uncalibrated cells
        io_svc.outputCommands.append("drop MuonTagger*PhiThetaPositioned")      # calibrated cells

    # drop hits/positioned cells/cluster cells if desired
    if not saveHits:
        io_svc.outputCommands.append("drop *%sContributions" % ecalBarrelReadoutName)
        io_svc.outputCommands.append("drop *%sContributions" % ecalBarrelReadoutName2)
        io_svc.outputCommands.append("drop *%sContributions" % ecalEndcapReadoutName)
        if runHCal:
            io_svc.outputCommands.append("drop *%sContributions" % hcalBarrelReadoutName)
            io_svc.outputCommands.append("drop *%sContributions" % hcalEndcapReadoutName)
    if not saveCells:
        io_svc.outputCommands.append("drop %s" % ecalBarrelPositionedCellsName)
        io_svc.outputCommands.append("drop %s" % ecalEndcapPositionedCellsName)
        if addNoise:
            io_svc.outputCommands.append("drop %sWithNoise*" % ecalBarrelPositionedCellsName)
            io_svc.outputCommands.append("drop %sWithNoise*" % ecalEndcapPositionedCellsName)
        if resegmentECalBarrel:
            io_svc.outputCommands.append("drop %s" % ecalBarrelPositionedCellsName2)
        if runHCal:
            io_svc.outputCommands.append("drop %s" % hcalBarrelPositionedCellsName)
            io_svc.outputCommands.append("drop %s" % hcalEndcapPositionedCellsName)
        if runMuon:
            io_svc.outputCommands.append("drop %s" % muonBarrelPositionedCellsName)
            io_svc.outputCommands.append("drop %s" % muonEndcapPositionedCellsName)
    if not saveClusterCells:
        io_svc.outputCommands.append("drop *Calo*Cluster*Cells*")
    # drop hits<->cells links if either of the two collections are not saved
    if not saveHits or not saveCells:
        io_svc.outputCommands.append("drop *SimCaloHitLinks")
    # drop cells<->MCParticles links if cells are not saved
    if not saveCells:
        io_svc.outputCommands.append("drop CaloHitMCParticleLinks")

    # if we decorate the clusters, we can drop the non-decorated ones
    if addShapeParameters:
        for algo in TopAlg:
            if algo.__class__.__name__ == "AugmentClustersFCCee":
                io_svc.outputCommands.append("drop %s" % algo.inClusters)

    # If running TRAPPIST, the unpaired clusters produced by PairCaloClustersPi0
    # can be dropped because TRAPPIST produces a copy with the score added.
    if runTRAPPISTTool:
        for algo in TopAlg:
            if algo.__class__.__name__ == "PairCaloClustersPi0":
                io_svc.outputCommands.append(
                    "drop %s" % algo.unpairedClusters.Path
               )

    # this dumps to a separate output ROOT file the Gaudi::accumulator histograms
    # filled by the scheduled algorithms, in our case ConformalTracking (if enabled)
    # and all the Si digitisers based on DDPlanarDigi
    if saveGaudiHists:
        from Configurables import RootHistSvc
        from Configurables import Gaudi__Histograming__Sink__Root as RootHistoSink
        hps = RootHistSvc("HistogramPersistencySvc")
        root_hist_svc = RootHistoSink("RootHistoSink")
        root_hist_svc.FileName = "ALLEGRO_gaudi_hist.root"
        ExtSvc += [root_hist_svc]

    # configure the application
    print("Scheduled algorithms:")
    print(TopAlg)
    print("External services:")
    print(ExtSvc)
    from k4FWCore import ApplicationMgr
    applicationMgr = ApplicationMgr(
        TopAlg=TopAlg,
        EvtSel='NONE',
        EvtMax=Nevts,
        ExtSvc=ExtSvc,
        StopOnSignal=True,
    )

    for algo in applicationMgr.TopAlg:
        algo.AuditExecute = True
        if verbose:
            algo.OutputLevel = DEBUG
