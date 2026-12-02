/*
    SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
    SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
*/

#include "TimelineCommandEngine.h"
#include "TimelineCommandServer.h"

#include <QCoreApplication>
#include <QDir>
#include <QElapsedTimer>
#include <QFileInfo>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLocalSocket>
#include <QSignalSpy>
#include <QThread>
#include <QtTest/QtTest>

#include <atomic>
#include <memory>
#include <vector>

using namespace BangOnPro;

namespace {

TimelineCommandBatch makeBaseBatch(const QString &requestId, qint64 expectedRevision, bool requiresApproval = false, bool dryRun = false)
{
    TimelineCommandBatch batch;
    batch.apiVersion = QString::fromLatin1(kTimelineApiVersion);
    batch.requestId = requestId;
    batch.projectId = QStringLiteral("proj-bangonpro-01");
    batch.sequenceId = QStringLiteral("seq-main");
    batch.expectedRevision = expectedRevision;
    batch.agentId = QStringLiteral("agent-editor-01");
    batch.agentRole = QStringLiteral("rough_cut_editor");
    batch.requiresApproval = requiresApproval;
    batch.transactionLabel = QStringLiteral("Test Edit Batch");
    batch.dryRun = dryRun;
    return batch;
}

TimelineOperation makeOp(const QString &opId, const QString &type)
{
    TimelineOperation op;
    op.opId = opId;
    op.type = type;
    op.confidence = 0.95;
    op.rationale = QStringLiteral("Unit test operation");
    return op;
}

// Records which batches the engine prepared (V1.8 prepareBatch hook).
class PreparingBackend : public InMemoryTimelineBackend
{
public:
    void prepareBatch(const TimelineCommandBatch &batch) override { prepared.append(batch.requestId); }
    QStringList prepared;
};

} // namespace

class TestTimelineCommandEngine : public QObject
{
    Q_OBJECT

private Q_SLOTS:
    void testMultiOpBatchExecution();
    void testMoveSyncDeleteAndJsonHistory();
    void testRevisionIncrementAndConflictDetection();
    void testAtomicRollbackMidBatch();
    void testApprovalWorkflowAcceptAndReject();
    void testProposalConflictAndRebase();
    void testUndoRedoRoundTrip();
    void testDryRunMode();
    void testLocalServerIpcRoundTrip();
    void testServerOversizedPayloadAndPipelining();
    void testValidationRejections();
    void testConcurrentSerializedWrites();
    void testStageTwoOperationsAndSelectiveApproval();
    void testStaleProposalManualEditAndExplicitRebase();
    void testContextSwitchAndDeletedEntityBlockRebase();
    void testPartialApprovalDependencyValidation();
    void testIsolatedPreviewNeverMutatesLiveTimeline();
    void testMalformedPayloadAndControlCharFuzzing();
    void testPrepareBatchRunsBeforeRealBatchesOnly();
    void testLiveViewRpcAndPerStepUndo();
};

void TestTimelineCommandEngine::testPrepareBatchRunsBeforeRealBatchesOnly()
{
    // V1.8: the live bridge switches an empty project to the footage's profile in prepareBatch; a dry run (a
    // preview) must never do that, and a stale batch must be refused before anything is prepared.
    auto backend = std::make_shared<PreparingBackend>();
    TimelineCommandEngine engine(backend);

    TimelineCommandBatch dry = makeBaseBatch(QStringLiteral("req-dry"), 0, false, true);
    TimelineOperation t1 = makeOp(QStringLiteral("op-dry"), QStringLiteral("create_track"));
    t1.trackId = QStringLiteral("V1");
    dry.operations.append(t1);
    QCOMPARE(engine.executeBatch(dry).status, CommandStatus::Ok);
    QVERIFY(backend->prepared.isEmpty());

    TimelineCommandBatch stale = makeBaseBatch(QStringLiteral("req-stale"), 7);
    stale.operations.append(t1);
    QCOMPARE(engine.executeBatch(stale).status, CommandStatus::RevisionConflict);
    QVERIFY(backend->prepared.isEmpty());

    TimelineCommandBatch real = makeBaseBatch(QStringLiteral("req-real"), 0);
    real.operations.append(t1);
    QCOMPARE(engine.executeBatch(real).status, CommandStatus::Ok);
    QCOMPARE(backend->prepared, QStringList{QStringLiteral("req-real")});
}

void TestTimelineCommandEngine::testMultiOpBatchExecution()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);

    TimelineCommandBatch batch = makeBaseBatch(QStringLiteral("req-multi-01"), 0, false, false);
    batch.transactionLabel = QStringLiteral("Full Editorial Assembly");

    // 1. create_sequence
    TimelineOperation opSeq = makeOp(QStringLiteral("op-seq"), QStringLiteral("create_sequence"));
    opSeq.params.insert(QStringLiteral("sequence_id"), QStringLiteral("seq-main"));
    opSeq.params.insert(QStringLiteral("name"), QStringLiteral("Episode 01 Master"));
    opSeq.params.insert(QStringLiteral("fps_num"), 25);
    opSeq.params.insert(QStringLiteral("fps_den"), 1);
    opSeq.params.insert(QStringLiteral("width"), 3840);
    opSeq.params.insert(QStringLiteral("height"), 2160);
    batch.operations.append(opSeq);

    // 2. import_media
    TimelineOperation opImport = makeOp(QStringLiteral("op-import"), QStringLiteral("import_media"));
    opImport.mediaRef = QStringLiteral("media-cam-a");
    opImport.params.insert(QStringLiteral("path"), QStringLiteral("/media/episode01/cam_a.mov"));
    opImport.params.insert(QStringLiteral("name"), QStringLiteral("Cam A Wide"));
    opImport.params.insert(QStringLiteral("duration_frames"), 1000);
    batch.operations.append(opImport);

    // 3. create_track (video)
    TimelineOperation opTrackV = makeOp(QStringLiteral("op-track-v1"), QStringLiteral("create_track"));
    opTrackV.trackId = QStringLiteral("V1");
    opTrackV.params.insert(QStringLiteral("kind"), QStringLiteral("video"));
    opTrackV.params.insert(QStringLiteral("name"), QStringLiteral("Camera A Video"));
    batch.operations.append(opTrackV);

    // 4. create_track (audio)
    TimelineOperation opTrackA = makeOp(QStringLiteral("op-track-a1"), QStringLiteral("create_track"));
    opTrackA.trackId = QStringLiteral("A1");
    opTrackA.params.insert(QStringLiteral("kind"), QStringLiteral("audio"));
    opTrackA.params.insert(QStringLiteral("name"), QStringLiteral("Host Dialogue"));
    batch.operations.append(opTrackA);

    // 5. place_clip
    TimelineOperation opPlace = makeOp(QStringLiteral("op-place-1"), QStringLiteral("place_clip"));
    opPlace.mediaRef = QStringLiteral("media-cam-a");
    opPlace.trackId = QStringLiteral("V1");
    opPlace.clipId = QStringLiteral("clip-intro");
    opPlace.frameRange = {0, 300, 0, 25, 1};
    batch.operations.append(opPlace);

    // 6. trim_clip
    TimelineOperation opTrim = makeOp(QStringLiteral("op-trim-1"), QStringLiteral("trim_clip"));
    opTrim.clipId = QStringLiteral("clip-intro");
    opTrim.frameRange = {25, 225, 0, 25, 1};
    batch.operations.append(opTrim);

    // 7. split_clip at timeline frame 100 (left duration 100, right duration 100)
    TimelineOperation opSplit = makeOp(QStringLiteral("op-split-1"), QStringLiteral("split_clip"));
    opSplit.clipId = QStringLiteral("clip-intro");
    opSplit.params.insert(QStringLiteral("split_frame"), 100);
    opSplit.params.insert(QStringLiteral("new_clip_id"), QStringLiteral("clip-intro-part2"));
    batch.operations.append(opSplit);

    // 8. add_effect
    TimelineOperation opFx = makeOp(QStringLiteral("op-fx-1"), QStringLiteral("add_effect"));
    opFx.clipId = QStringLiteral("clip-intro");
    opFx.params.insert(QStringLiteral("effect_id"), QStringLiteral("frei0r.coloradj_RGB"));
    opFx.params.insert(QStringLiteral("instance_id"), QStringLiteral("fx-grade-1"));
    QJsonObject fxParams;
    fxParams.insert(QStringLiteral("R"), 0.55);
    opFx.params.insert(QStringLiteral("parameters"), fxParams);
    batch.operations.append(opFx);

    // 9. set_effect_param
    TimelineOperation opFxParam = makeOp(QStringLiteral("op-fx-param-1"), QStringLiteral("set_effect_param"));
    opFxParam.clipId = QStringLiteral("clip-intro");
    opFxParam.params.insert(QStringLiteral("effect_instance_id"), QStringLiteral("fx-grade-1"));
    opFxParam.params.insert(QStringLiteral("param_name"), QStringLiteral("G"));
    opFxParam.params.insert(QStringLiteral("value"), 0.52);
    batch.operations.append(opFxParam);

    // 10. set_keyframe
    TimelineOperation opKf = makeOp(QStringLiteral("op-kf-1"), QStringLiteral("set_keyframe"));
    opKf.clipId = QStringLiteral("clip-intro");
    opKf.params.insert(QStringLiteral("effect_instance_id"), QStringLiteral("fx-grade-1"));
    opKf.params.insert(QStringLiteral("param_name"), QStringLiteral("R"));
    opKf.params.insert(QStringLiteral("frame"), 50);
    opKf.params.insert(QStringLiteral("value"), 0.65);
    opKf.params.insert(QStringLiteral("interpolation"), QStringLiteral("smooth"));
    batch.operations.append(opKf);

    // 11. set_audio_level
    TimelineOperation opAudio = makeOp(QStringLiteral("op-audio-1"), QStringLiteral("set_audio_level"));
    opAudio.clipId = QStringLiteral("clip-intro");
    opAudio.params.insert(QStringLiteral("gain_db"), -3.5);
    batch.operations.append(opAudio);

    // 12. add_audio_filter
    TimelineOperation opAudioFilter = makeOp(QStringLiteral("op-afx-1"), QStringLiteral("add_audio_filter"));
    opAudioFilter.trackId = QStringLiteral("A1");
    opAudioFilter.params.insert(QStringLiteral("filter_id"), QStringLiteral("avfilter.loudnorm"));
    batch.operations.append(opAudioFilter);

    // 13. add_caption
    TimelineOperation opCap = makeOp(QStringLiteral("op-cap-1"), QStringLiteral("add_caption"));
    opCap.frameRange = {0, 75, 10, 25, 1};
    opCap.params.insert(QStringLiteral("text"), QStringLiteral("Welcome to Bang On Pro"));
    opCap.params.insert(QStringLiteral("speaker"), QStringLiteral("Host"));
    batch.operations.append(opCap);

    // 14. add_marker
    TimelineOperation opMarker = makeOp(QStringLiteral("op-mkr-1"), QStringLiteral("add_marker"));
    opMarker.frameRange.timelineStart = 100;
    opMarker.params.insert(QStringLiteral("label"), QStringLiteral("Beat Drop Cut"));
    opMarker.params.insert(QStringLiteral("category"), QStringLiteral("pacing"));
    batch.operations.append(opMarker);

    // 15. select_camera
    TimelineOperation opCam = makeOp(QStringLiteral("op-cam-1"), QStringLiteral("select_camera"));
    opCam.clipId = QStringLiteral("clip-intro-part2");
    opCam.frameRange.timelineStart = 100;
    opCam.params.insert(QStringLiteral("camera_id"), QStringLiteral("cam-b-closeup"));
    batch.operations.append(opCam);

    // 16. export_sequence
    TimelineOperation opExport = makeOp(QStringLiteral("op-exp-1"), QStringLiteral("export_sequence"));
    opExport.params.insert(QStringLiteral("output_path"), QStringLiteral("/exports/ep01_master.mp4"));
    opExport.params.insert(QStringLiteral("preset"), QStringLiteral("youtube_4k_h264"));
    batch.operations.append(opExport);

    // Verify JSON round-trip of the batch before executing.
    const QJsonObject batchJson = TimelineCommandEngine::batchToJson(batch);
    TimelineCommandBatch parsedBatch;
    QString parseErr;
    QVERIFY2(TimelineCommandEngine::batchFromJson(batchJson, &parsedBatch, &parseErr), qPrintable(parseErr));

    const TimelineCommandResponse resp = engine.executeBatch(parsedBatch);
    QVERIFY2(resp.status == CommandStatus::Ok, qPrintable(resp.errorMessage));
    QCOMPARE(resp.previousRevision, 0);
    QCOMPARE(resp.currentRevision, 1);
    QCOMPARE(engine.currentRevision(), 1);
    QCOMPARE(resp.results.size(), 16);
    for (const TimelineOperationResult &r : resp.results) {
        QVERIFY2(r.applied, qPrintable(r.message));
    }

    // Verify resulting timeline state.
    QVERIFY(backend->hasSequence(QStringLiteral("seq-main")));
    QVERIFY(backend->hasMedia(QStringLiteral("media-cam-a")));
    QVERIFY(backend->hasTrack(QStringLiteral("V1")));
    QVERIFY(backend->hasTrack(QStringLiteral("A1")));
    QVERIFY(backend->hasClip(QStringLiteral("clip-intro")));
    QVERIFY(backend->hasClip(QStringLiteral("clip-intro-part2")));

    const auto leftClip = backend->clip(QStringLiteral("clip-intro"));
    const auto rightClip = backend->clip(QStringLiteral("clip-intro-part2"));
    QVERIFY(leftClip.has_value());
    QVERIFY(rightClip.has_value());
    QCOMPARE(leftClip->frameRange.inFrame, 25);
    QCOMPARE(leftClip->frameRange.outFrame, 125);
    QCOMPARE(leftClip->frameRange.timelineStart, 0);
    QCOMPARE(leftClip->duration(), 100);
    QCOMPARE(rightClip->frameRange.inFrame, 125);
    QCOMPARE(rightClip->frameRange.outFrame, 225);
    QCOMPARE(rightClip->frameRange.timelineStart, 100);
    QCOMPARE(rightClip->duration(), 100);
    QCOMPARE(rightClip->cameraId, QStringLiteral("cam-b-closeup"));

    QCOMPARE(leftClip->effects.size(), 1);
    QCOMPARE(leftClip->effects.first().instanceId, QStringLiteral("fx-grade-1"));
    QCOMPARE(leftClip->effects.first().parameters.value(QStringLiteral("G")).toDouble(), 0.52);
    QVERIFY(leftClip->effects.first().keyframes.contains(QStringLiteral("R")));
    QCOMPARE(leftClip->effects.first().keyframes.value(QStringLiteral("R")).size(), 1);
    QCOMPARE(leftClip->effects.first().keyframes.value(QStringLiteral("R")).first().frame, 50);
    QCOMPARE(leftClip->audioGainDb, -3.5);

    const auto audioTrack = backend->track(QStringLiteral("A1"));
    QVERIFY(audioTrack.has_value());
    QCOMPARE(audioTrack->effects.size(), 1);
    QVERIFY(audioTrack->effects.first().isAudioFilter);

    QCOMPARE(backend->captions().size(), 1);
    QCOMPARE(backend->captions().first().text, QStringLiteral("Welcome to Bang On Pro"));
    QCOMPARE(backend->markers().size(), 1);
    QCOMPARE(backend->markers().first().label, QStringLiteral("Beat Drop Cut"));
    QCOMPARE(backend->cameraSelections().size(), 1);
    QCOMPARE(backend->exportRequests().size(), 1);
    QCOMPARE(engine.activityLogJson().size(), 1);
}

void TestTimelineCommandEngine::testRevisionIncrementAndConflictDetection()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);
    QSignalSpy revSpy(&engine, &TimelineCommandEngine::revisionChanged);

    TimelineCommandBatch b1 = makeBaseBatch(QStringLiteral("req-rev-1"), 0);
    TimelineOperation op1 = makeOp(QStringLiteral("op-1"), QStringLiteral("create_track"));
    op1.trackId = QStringLiteral("V1");
    b1.operations.append(op1);

    const TimelineCommandResponse r1 = engine.executeBatch(b1);
    QCOMPARE(r1.status, CommandStatus::Ok);
    QCOMPARE(r1.previousRevision, 0);
    QCOMPARE(r1.currentRevision, 1);
    QCOMPARE(engine.currentRevision(), 1);
    QCOMPARE(revSpy.count(), 1);

    // Stale expected_revision = 0 must fail with RevisionConflict and NOT mutate state.
    TimelineCommandBatch stale = makeBaseBatch(QStringLiteral("req-rev-stale"), 0);
    TimelineOperation opStale = makeOp(QStringLiteral("op-stale"), QStringLiteral("create_track"));
    opStale.trackId = QStringLiteral("V2");
    stale.operations.append(opStale);

    const TimelineCommandResponse rStale = engine.executeBatch(stale);
    QCOMPARE(rStale.status, CommandStatus::RevisionConflict);
    QCOMPARE(rStale.previousRevision, 1);
    QCOMPARE(rStale.currentRevision, 1);
    QCOMPARE(engine.currentRevision(), 1);
    QVERIFY(!backend->hasTrack(QStringLiteral("V2")));

    // Matching expected_revision = 1 succeeds and increments to 2.
    stale.requestId = QStringLiteral("req-rev-2");
    stale.expectedRevision = 1;
    const TimelineCommandResponse r2 = engine.executeBatch(stale);
    QCOMPARE(r2.status, CommandStatus::Ok);
    QCOMPARE(r2.previousRevision, 1);
    QCOMPARE(r2.currentRevision, 2);
    QVERIFY(backend->hasTrack(QStringLiteral("V2")));
}

void TestTimelineCommandEngine::testAtomicRollbackMidBatch()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);

    // Seed revision 1 with a bin asset so we verify rollback restores non-empty state accurately.
    TimelineCommandBatch seed = makeBaseBatch(QStringLiteral("req-seed"), 0);
    TimelineOperation imp = makeOp(QStringLiteral("op-imp"), QStringLiteral("import_media"));
    imp.mediaRef = QStringLiteral("media-seed");
    imp.params.insert(QStringLiteral("path"), QStringLiteral("/media/seed.mp4"));
    imp.params.insert(QStringLiteral("duration_frames"), 500);
    seed.operations.append(imp);
    QCOMPARE(engine.executeBatch(seed).status, CommandStatus::Ok);
    QCOMPARE(engine.currentRevision(), 1);

    const QJsonObject stateBefore = backend->exportStateJson();
    const int undoDepthBefore = engine.undoDepth();

    // Batch of 3 operations: op #1 and op #2 succeed, op #3 fails mid-flight (nonexistent clip).
    TimelineCommandBatch failing = makeBaseBatch(QStringLiteral("req-atomic-fail"), 1);

    TimelineOperation op1 = makeOp(QStringLiteral("op-1"), QStringLiteral("create_track"));
    op1.trackId = QStringLiteral("V-temp");
    failing.operations.append(op1);

    TimelineOperation op2 = makeOp(QStringLiteral("op-2"), QStringLiteral("place_clip"));
    op2.trackId = QStringLiteral("V-temp");
    op2.mediaRef = QStringLiteral("media-seed");
    op2.clipId = QStringLiteral("clip-temp");
    op2.frameRange = {0, 120, 0, 25, 1};
    failing.operations.append(op2);

    TimelineOperation op3 = makeOp(QStringLiteral("op-3"), QStringLiteral("trim_clip"));
    op3.clipId = QStringLiteral("clip-does-not-exist");
    op3.frameRange = {10, 90, 0, 25, 1};
    failing.operations.append(op3);

    QSignalSpy rbSpy(&engine, &TimelineCommandEngine::transactionRolledBack);
    const TimelineCommandResponse resp = engine.executeBatch(failing);

    QCOMPARE(resp.status, CommandStatus::RolledBack);
    QCOMPARE(resp.previousRevision, 1);
    QCOMPARE(resp.currentRevision, 1);
    QCOMPARE(engine.currentRevision(), 1);
    QCOMPARE(rbSpy.count(), 1);
    QCOMPARE(resp.results.size(), 3);
    QVERIFY(!resp.results[0].applied);
    QVERIFY(resp.results[0].metadata.value(QStringLiteral("rolled_back")).toBool());
    QVERIFY(!resp.results[1].applied);
    QVERIFY(resp.results[1].metadata.value(QStringLiteral("rolled_back")).toBool());
    QVERIFY(!resp.results[2].applied);

    // State must be byte-for-byte identical to pre-transaction snapshot.
    QVERIFY(!backend->hasTrack(QStringLiteral("V-temp")));
    QVERIFY(!backend->hasClip(QStringLiteral("clip-temp")));
    QCOMPARE(backend->exportStateJson(), stateBefore);

    // T4: the undo stack and the edit counter are exactly as before too. Nothing of the failed batch can be
    // undone, and one undo reverts the batch before it, as if the failed batch had never been sent.
    QCOMPARE(engine.undoDepth(), undoDepthBefore);
    QVERIFY(engine.canUndo());
    QCOMPARE(engine.undoLastTransaction().status, CommandStatus::Ok);
    QCOMPARE(engine.undoDepth(), undoDepthBefore - 1);
    QCOMPARE(engine.currentRevision(), 2);
    QVERIFY(!backend->hasTrack(QStringLiteral("V-temp")));
}

void TestTimelineCommandEngine::testApprovalWorkflowAcceptAndReject()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);

    QSignalSpy stagedSpy(&engine, &TimelineCommandEngine::proposalStaged);
    QSignalSpy resolvedSpy(&engine, &TimelineCommandEngine::proposalResolved);

    // Proposal 1: staged -> approved -> applied.
    TimelineCommandBatch prop1 = makeBaseBatch(QStringLiteral("req-prop-approve"), 0, true, false);
    TimelineOperation op1 = makeOp(QStringLiteral("op-track"), QStringLiteral("create_track"));
    op1.trackId = QStringLiteral("V-ai");
    prop1.operations.append(op1);

    const TimelineCommandResponse stageResp1 = engine.executeBatch(prop1);
    QCOMPARE(stageResp1.status, CommandStatus::PendingApproval);
    QCOMPARE(engine.currentRevision(), 0);
    QVERIFY(!backend->hasTrack(QStringLiteral("V-ai")));
    QCOMPARE(engine.pendingProposals().size(), 1);
    QCOMPARE(stagedSpy.count(), 1);
    QVERIFY(engine.pendingProposals().first().proposedDiff.value(QStringLiteral("preview_valid")).toBool());

    const TimelineCommandResponse approveResp = engine.approveProposal(QStringLiteral("req-prop-approve"));
    QCOMPARE(approveResp.status, CommandStatus::Ok);
    QCOMPARE(approveResp.previousRevision, 0);
    QCOMPARE(approveResp.currentRevision, 1);
    QVERIFY(backend->hasTrack(QStringLiteral("V-ai")));
    QVERIFY(engine.pendingProposals().isEmpty());
    QCOMPARE(resolvedSpy.count(), 1);

    // Proposal 2: staged -> rejected -> discarded.
    TimelineCommandBatch prop2 = makeBaseBatch(QStringLiteral("req-prop-reject"), 1, true, false);
    TimelineOperation op2 = makeOp(QStringLiteral("op-track-2"), QStringLiteral("create_track"));
    op2.trackId = QStringLiteral("V-rejected");
    prop2.operations.append(op2);

    const TimelineCommandResponse stageResp2 = engine.executeBatch(prop2);
    QCOMPARE(stageResp2.status, CommandStatus::PendingApproval);
    QCOMPARE(engine.pendingProposals().size(), 1);

    QVERIFY(engine.rejectProposal(QStringLiteral("req-prop-reject"), QStringLiteral("Director prefers manual layout")));
    QVERIFY(!engine.rejectProposal(QStringLiteral("req-prop-reject")));
    QVERIFY(engine.pendingProposals().isEmpty());
    QCOMPARE(engine.currentRevision(), 1);
    QVERIFY(!backend->hasTrack(QStringLiteral("V-rejected")));
}

void TestTimelineCommandEngine::testUndoRedoRoundTrip()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);

    const QJsonObject snap0 = backend->exportStateJson();

    // Commit 1: import + create track
    TimelineCommandBatch b1 = makeBaseBatch(QStringLiteral("req-ur-1"), 0);
    TimelineOperation opImp = makeOp(QStringLiteral("op-imp"), QStringLiteral("import_media"));
    opImp.mediaRef = QStringLiteral("m1");
    opImp.params.insert(QStringLiteral("path"), QStringLiteral("/media/a.mov"));
    opImp.params.insert(QStringLiteral("duration_frames"), 400);
    TimelineOperation opTrk = makeOp(QStringLiteral("op-trk"), QStringLiteral("create_track"));
    opTrk.trackId = QStringLiteral("V1");
    b1.operations = {opImp, opTrk};
    QCOMPARE(engine.executeBatch(b1).status, CommandStatus::Ok);
    const QJsonObject snap1 = backend->exportStateJson();

    // Commit 2: place clip
    TimelineCommandBatch b2 = makeBaseBatch(QStringLiteral("req-ur-2"), 1);
    TimelineOperation opClip = makeOp(QStringLiteral("op-clip"), QStringLiteral("place_clip"));
    opClip.mediaRef = QStringLiteral("m1");
    opClip.trackId = QStringLiteral("V1");
    opClip.clipId = QStringLiteral("c1");
    opClip.frameRange = {0, 100, 0, 25, 1};
    b2.operations = {opClip};
    QCOMPARE(engine.executeBatch(b2).status, CommandStatus::Ok);
    const QJsonObject snap2 = backend->exportStateJson();
    QCOMPARE(engine.currentRevision(), 2);

    // Undo #1 -> restores snap1
    const TimelineCommandResponse u1 = engine.undoLastTransaction();
    QCOMPARE(u1.status, CommandStatus::Ok);
    QCOMPARE(u1.previousRevision, 2);
    QCOMPARE(u1.currentRevision, 3);
    QVERIFY(!backend->hasClip(QStringLiteral("c1")));
    QVERIFY(backend->hasTrack(QStringLiteral("V1")));
    QCOMPARE(backend->exportStateJson(), snap1);
    QVERIFY(engine.canRedo());

    // Undo #2 -> restores snap0
    const TimelineCommandResponse u2 = engine.undoLastTransaction();
    QCOMPARE(u2.status, CommandStatus::Ok);
    QCOMPARE(u2.currentRevision, 4);
    QVERIFY(!backend->hasTrack(QStringLiteral("V1")));
    QCOMPARE(backend->exportStateJson(), snap0);
    QVERIFY(!engine.canUndo());

    // Redo #1 -> restores snap1
    const TimelineCommandResponse r1 = engine.redoLastTransaction();
    QCOMPARE(r1.status, CommandStatus::Ok);
    QCOMPARE(r1.currentRevision, 5);
    QCOMPARE(backend->exportStateJson(), snap1);

    // Redo #2 -> restores snap2
    const TimelineCommandResponse r2 = engine.redoLastTransaction();
    QCOMPARE(r2.status, CommandStatus::Ok);
    QCOMPARE(r2.currentRevision, 6);
    QVERIFY(backend->hasClip(QStringLiteral("c1")));
    QCOMPARE(backend->exportStateJson(), snap2);
    QVERIFY(!engine.canRedo());
}

void TestTimelineCommandEngine::testDryRunMode()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);
    const QJsonObject initialSnap = backend->exportStateJson();

    TimelineCommandBatch dryBatch = makeBaseBatch(QStringLiteral("req-dry-1"), 0, true, true);
    TimelineOperation opImp = makeOp(QStringLiteral("op-imp"), QStringLiteral("import_media"));
    opImp.mediaRef = QStringLiteral("m-dry");
    opImp.params.insert(QStringLiteral("path"), QStringLiteral("/media/dry.mov"));
    opImp.params.insert(QStringLiteral("duration_frames"), 200);
    TimelineOperation opTrk = makeOp(QStringLiteral("op-trk"), QStringLiteral("create_track"));
    opTrk.trackId = QStringLiteral("V-dry");
    TimelineOperation opClip = makeOp(QStringLiteral("op-clip"), QStringLiteral("place_clip"));
    opClip.mediaRef = QStringLiteral("m-dry");
    opClip.trackId = QStringLiteral("V-dry");
    opClip.clipId = QStringLiteral("c-dry");
    opClip.frameRange = {0, 150, 0, 25, 1};
    dryBatch.operations = {opImp, opTrk, opClip};

    const TimelineCommandResponse resp = engine.executeBatch(dryBatch);
    QCOMPARE(resp.status, CommandStatus::Ok);
    QCOMPARE(resp.previousRevision, 0);
    QCOMPARE(resp.currentRevision, 0);
    QCOMPARE(engine.currentRevision(), 0);
    QCOMPARE(resp.results.size(), 3);
    for (const TimelineOperationResult &r : resp.results) {
        QVERIFY(r.applied);
        QVERIFY(r.metadata.value(QStringLiteral("dry_run")).toBool());
    }
    QVERIFY(!backend->hasMedia(QStringLiteral("m-dry")));
    QVERIFY(!backend->hasTrack(QStringLiteral("V-dry")));
    QVERIFY(!backend->hasClip(QStringLiteral("c-dry")));
    QCOMPARE(backend->exportStateJson(), initialSnap);
}

void TestTimelineCommandEngine::testLocalServerIpcRoundTrip()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);
    TimelineCommandServer server(&engine);

    const QString sockPath = QDir(QDir::tempPath()).filePath(QStringLiteral("bangonpro-test-%1.sock").arg(QCoreApplication::applicationPid()));
    QString startErr;
    QVERIFY2(server.start(sockPath, &startErr), qPrintable(startErr));
    QVERIFY(server.isListening());
    QCOMPARE(server.socketPath(), sockPath);

#ifdef Q_OS_UNIX
    const QFileDevice::Permissions perms = QFileInfo(sockPath).permissions();
    QVERIFY((perms & QFileDevice::ReadGroup) == 0);
    QVERIFY((perms & QFileDevice::WriteGroup) == 0);
    QVERIFY((perms & QFileDevice::ReadOther) == 0);
    QVERIFY((perms & QFileDevice::WriteOther) == 0);
#endif

    QLocalSocket client;
    client.connectToServer(sockPath);
    QVERIFY(client.waitForConnected(2000));

    auto sendAndReceive = [&client](const QByteArray &payload) -> QJsonObject {
        client.write(payload);
        client.write("\n", 1);
        client.flush();

        QByteArray received;
        QElapsedTimer timer;
        timer.start();
        while (!received.contains('\n') && timer.elapsed() < 3000) {
            QCoreApplication::processEvents(QEventLoop::AllEvents, 20);
            if (client.bytesAvailable() > 0) {
                received.append(client.readAll());
            } else {
                client.waitForReadyRead(20);
                received.append(client.readAll());
            }
        }
        const int nl = received.indexOf('\n');
        const QByteArray line = (nl >= 0) ? received.left(nl) : received;
        return QJsonDocument::fromJson(line).object();
    };

    // 1. Send valid Timeline Command API v1 JSON payload over local socket.
    TimelineCommandBatch batch = makeBaseBatch(QStringLiteral("req-ipc-1"), 0, false, false);
    TimelineOperation opTrk = makeOp(QStringLiteral("op-ipc-trk"), QStringLiteral("create_track"));
    opTrk.trackId = QStringLiteral("V-ipc");
    batch.operations.append(opTrk);

    const QByteArray reqBytes = QJsonDocument(TimelineCommandEngine::batchToJson(batch)).toJson(QJsonDocument::Compact);
    const QJsonObject resp1 = sendAndReceive(reqBytes);
    QCOMPARE(resp1.value(QStringLiteral("status")).toString(), QStringLiteral("ok"));
    QCOMPARE(resp1.value(QStringLiteral("request_id")).toString(), QStringLiteral("req-ipc-1"));
    QCOMPARE(resp1.value(QStringLiteral("current_revision")).toInt(), 1);
    QVERIFY(backend->hasTrack(QStringLiteral("V-ipc")));

    // 2. Send stale revision over IPC -> revision_conflict.
    const QJsonObject respConflict = sendAndReceive(reqBytes);
    QCOMPARE(respConflict.value(QStringLiteral("status")).toString(), QStringLiteral("revision_conflict"));
    QCOMPARE(respConflict.value(QStringLiteral("current_revision")).toInt(), 1);

    // 3. Send malformed JSON -> validation_error without dropping server.
    const QJsonObject respMalformed = sendAndReceive(QByteArray("{not-json"));
    QCOMPARE(respMalformed.value(QStringLiteral("status")).toString(), QStringLiteral("validation_error"));

    // 4. Send lightweight RPC inspection query.
    const QJsonObject respRev = sendAndReceive(QByteArray("{\"rpc_method\":\"get_revision\",\"request_id\":\"rpc-1\"}"));
    QCOMPARE(respRev.value(QStringLiteral("status")).toString(), QStringLiteral("ok"));
    QCOMPARE(respRev.value(QStringLiteral("current_revision")).toInt(), 1);

    client.disconnectFromServer();
    server.stop();
    QVERIFY(!server.isListening());
    QVERIFY(!QFileInfo::exists(sockPath));
}

void TestTimelineCommandEngine::testValidationRejections()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);

    // 1. Malformed JSON
    {
        const QByteArray out = engine.executeJson(QByteArray("{{{broken"));
        const QJsonObject obj = QJsonDocument::fromJson(out).object();
        QCOMPARE(obj.value(QStringLiteral("status")).toString(), QStringLiteral("validation_error"));
    }

    // 2. Unknown operation type
    {
        TimelineCommandBatch b = makeBaseBatch(QStringLiteral("req-bad-op"), 0);
        b.operations.append(makeOp(QStringLiteral("op-1"), QStringLiteral("run_shell_command")));
        const TimelineCommandResponse r = engine.executeBatch(b);
        QCOMPARE(r.status, CommandStatus::ValidationError);
    }

    // 3. Invalid frame range (out_frame < in_frame)
    {
        TimelineCommandBatch b = makeBaseBatch(QStringLiteral("req-bad-range"), 0);
        TimelineOperation op = makeOp(QStringLiteral("op-1"), QStringLiteral("place_clip"));
        op.trackId = QStringLiteral("V1");
        op.mediaRef = QStringLiteral("m1");
        op.frameRange = {150, 50, 0, 25, 1};
        b.operations.append(op);
        const TimelineCommandResponse r = engine.executeBatch(b);
        QCOMPARE(r.status, CommandStatus::ValidationError);
    }

    // 4. Wrong API version
    {
        TimelineCommandBatch b = makeBaseBatch(QStringLiteral("req-bad-ver"), 0);
        b.apiVersion = QStringLiteral("2.0");
        b.operations.append(makeOp(QStringLiteral("op-1"), QStringLiteral("create_track")));
        const TimelineCommandResponse r = engine.executeBatch(b);
        QCOMPARE(r.status, CommandStatus::ValidationError);
    }

    // 5. Missing actor / empty operations / duplicate op_id / invalid confidence
    {
        TimelineCommandBatch b = makeBaseBatch(QStringLiteral("req-empty-ops"), 0);
        QCOMPARE(engine.executeBatch(b).status, CommandStatus::ValidationError);

        TimelineCommandBatch dup = makeBaseBatch(QStringLiteral("req-dup-op"), 0);
        dup.operations.append(makeOp(QStringLiteral("dup-id"), QStringLiteral("create_track")));
        dup.operations.append(makeOp(QStringLiteral("dup-id"), QStringLiteral("create_track")));
        QCOMPARE(engine.executeBatch(dup).status, CommandStatus::ValidationError);

        TimelineCommandBatch badConf = makeBaseBatch(QStringLiteral("req-bad-conf"), 0);
        TimelineOperation op = makeOp(QStringLiteral("op-1"), QStringLiteral("create_track"));
        op.confidence = 1.75;
        badConf.operations.append(op);
        QCOMPARE(engine.executeBatch(badConf).status, CommandStatus::ValidationError);
    }

    // 6. Missing required JSON field (expected_revision)
    {
        const QByteArray missingRev = QByteArray("{\"api_version\":\"1.0\",\"request_id\":\"r1\",\"project_id\":\"p1\",\"sequence_id\":\"s1\","
                                                 "\"actor\":{\"agent_id\":\"a\",\"role\":\"r\"},\"operations\":[{\"op_id\":\"1\",\"type\":\"create_track\"}]}");
        const QJsonObject obj = QJsonDocument::fromJson(engine.executeJson(missingRev)).object();
        QCOMPARE(obj.value(QStringLiteral("status")).toString(), QStringLiteral("validation_error"));
    }

    QCOMPARE(engine.currentRevision(), 0);
    QVERIFY(backend->tracks().isEmpty());
}

void TestTimelineCommandEngine::testConcurrentSerializedWrites()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);

    constexpr int kWorkers = 8;
    std::atomic<int> okCount{0};
    std::atomic<int> conflictCount{0};

    std::vector<std::unique_ptr<QThread>> threads;
    threads.reserve(kWorkers);

    for (int i = 0; i < kWorkers; ++i) {
        threads.emplace_back(QThread::create([&engine, &okCount, &conflictCount, i]() {
            TimelineCommandBatch batch = makeBaseBatch(QStringLiteral("req-race-%1").arg(i), 0, false, false);
            TimelineOperation op = makeOp(QStringLiteral("op-race-%1").arg(i), QStringLiteral("create_track"));
            op.trackId = QStringLiteral("V-race-%1").arg(i);
            batch.operations.append(op);

            const TimelineCommandResponse resp = engine.executeBatch(batch);
            if (resp.status == CommandStatus::Ok) {
                okCount.fetch_add(1);
            } else if (resp.status == CommandStatus::RevisionConflict) {
                conflictCount.fetch_add(1);
            }
        }));
    }

    for (auto &t : threads) {
        t->start();
    }
    for (auto &t : threads) {
        t->wait();
    }

    QCOMPARE(okCount.load(), 1);
    QCOMPARE(conflictCount.load(), kWorkers - 1);
    QCOMPARE(engine.currentRevision(), 1);
    QCOMPARE(backend->tracks().size(), 1);
}

void TestTimelineCommandEngine::testMoveSyncDeleteAndJsonHistory()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);

    // Setup two tracks and two clips, then sync, move, and delete one.
    TimelineCommandBatch setup = makeBaseBatch(QStringLiteral("req-msd-1"), 0);
    TimelineOperation imp = makeOp(QStringLiteral("op-imp"), QStringLiteral("import_media"));
    imp.mediaRef = QStringLiteral("m-sync");
    imp.params.insert(QStringLiteral("path"), QStringLiteral("/media/sync.mov"));
    imp.params.insert(QStringLiteral("duration_frames"), 600);

    TimelineOperation t1 = makeOp(QStringLiteral("op-t1"), QStringLiteral("create_track"));
    t1.trackId = QStringLiteral("V1");
    TimelineOperation t2 = makeOp(QStringLiteral("op-t2"), QStringLiteral("create_track"));
    t2.trackId = QStringLiteral("V2");

    TimelineOperation p1 = makeOp(QStringLiteral("op-p1"), QStringLiteral("place_clip"));
    p1.mediaRef = QStringLiteral("m-sync");
    p1.trackId = QStringLiteral("V1");
    p1.clipId = QStringLiteral("c1");
    p1.frameRange = {0, 120, 50, 25, 1};

    TimelineOperation p2 = makeOp(QStringLiteral("op-p2"), QStringLiteral("place_clip"));
    p2.mediaRef = QStringLiteral("m-sync");
    p2.trackId = QStringLiteral("V2");
    p2.clipId = QStringLiteral("c2");
    p2.frameRange = {0, 120, 10, 25, 1};

    TimelineOperation syncOp = makeOp(QStringLiteral("op-sync"), QStringLiteral("sync_clips"));
    QJsonArray ids;
    ids.append(QStringLiteral("c1"));
    ids.append(QStringLiteral("c2"));
    syncOp.params.insert(QStringLiteral("clip_ids"), ids);
    syncOp.params.insert(QStringLiteral("reference_clip_id"), QStringLiteral("c1"));
    QJsonObject offsets;
    offsets.insert(QStringLiteral("c1"), 0);
    offsets.insert(QStringLiteral("c2"), 15);
    syncOp.params.insert(QStringLiteral("offsets"), offsets);

    TimelineOperation moveOp = makeOp(QStringLiteral("op-move"), QStringLiteral("move_clip"));
    moveOp.clipId = QStringLiteral("c2");
    moveOp.trackId = QStringLiteral("V1");
    moveOp.frameRange.timelineStart = 200;

    setup.operations = {imp, t1, t2, p1, p2, syncOp, moveOp};
    const TimelineCommandResponse r1 = engine.executeBatch(setup);
    QVERIFY2(r1.status == CommandStatus::Ok, qPrintable(r1.errorMessage));
    QCOMPARE(backend->syncGroups().size(), 1);
    QCOMPARE(backend->clip(QStringLiteral("c2"))->trackId, QStringLiteral("V1"));
    QCOMPARE(backend->clip(QStringLiteral("c2"))->frameRange.timelineStart, 200);

    // Delete clip c2 in revision 1 -> 2.
    TimelineCommandBatch delBatch = makeBaseBatch(QStringLiteral("req-msd-2"), 1);
    TimelineOperation delOp = makeOp(QStringLiteral("op-del"), QStringLiteral("delete_clip"));
    delOp.clipId = QStringLiteral("c2");
    delBatch.operations.append(delOp);
    QCOMPARE(engine.executeBatch(delBatch).status, CommandStatus::Ok);
    QVERIFY(!backend->hasClip(QStringLiteral("c2")));

    // Execute JSON "undo" command -> restores c2.
    TimelineCommandBatch undoBatch = makeBaseBatch(QStringLiteral("req-json-undo"), 2);
    undoBatch.operations.append(makeOp(QStringLiteral("op-undo"), QStringLiteral("undo")));
    const QByteArray undoJson = QJsonDocument(TimelineCommandEngine::batchToJson(undoBatch)).toJson(QJsonDocument::Compact);
    const QJsonObject undoResp = QJsonDocument::fromJson(engine.executeJson(undoJson)).object();
    QCOMPARE(undoResp.value(QStringLiteral("status")).toString(), QStringLiteral("ok"));
    QCOMPARE(undoResp.value(QStringLiteral("current_revision")).toInt(), 3);
    QVERIFY(backend->hasClip(QStringLiteral("c2")));

    // Execute JSON "redo" command -> removes c2 again.
    TimelineCommandBatch redoBatch = makeBaseBatch(QStringLiteral("req-json-redo"), 3);
    redoBatch.operations.append(makeOp(QStringLiteral("op-redo"), QStringLiteral("redo")));
    const QByteArray redoJson = QJsonDocument(TimelineCommandEngine::batchToJson(redoBatch)).toJson(QJsonDocument::Compact);
    const QJsonObject redoResp = QJsonDocument::fromJson(engine.executeJson(redoJson)).object();
    QCOMPARE(redoResp.value(QStringLiteral("status")).toString(), QStringLiteral("ok"));
    QCOMPARE(redoResp.value(QStringLiteral("current_revision")).toInt(), 4);
    QVERIFY(!backend->hasClip(QStringLiteral("c2")));
}

void TestTimelineCommandEngine::testProposalConflictAndRebase()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);

    // Stage a proposal targeting revision 0.
    TimelineCommandBatch staged = makeBaseBatch(QStringLiteral("req-staged-stale"), 0, true, false);
    TimelineOperation opStaged = makeOp(QStringLiteral("op-s1"), QStringLiteral("create_track"));
    opStaged.trackId = QStringLiteral("V-staged");
    staged.operations.append(opStaged);
    QCOMPARE(engine.executeBatch(staged).status, CommandStatus::PendingApproval);

    // Advance revision to 1 via an immediate edit.
    TimelineCommandBatch immediate = makeBaseBatch(QStringLiteral("req-imm"), 0, false, false);
    TimelineOperation opImm = makeOp(QStringLiteral("op-i1"), QStringLiteral("create_track"));
    opImm.trackId = QStringLiteral("V-imm");
    immediate.operations.append(opImm);
    QCOMPARE(engine.executeBatch(immediate).status, CommandStatus::Ok);
    QCOMPARE(engine.currentRevision(), 1);

    // Approving without rebase must detect stale revision conflict and keep proposal pending.
    const TimelineCommandResponse conflictResp = engine.approveProposal(QStringLiteral("req-staged-stale"), false);
    QCOMPARE(conflictResp.status, CommandStatus::RevisionConflict);
    QCOMPARE(engine.pendingProposals().size(), 1);
    QVERIFY(!backend->hasTrack(QStringLiteral("V-staged")));

    // Approving with rebase applies cleanly at revision 1 -> 2.
    const TimelineCommandResponse rebaseResp = engine.approveProposal(QStringLiteral("req-staged-stale"), true);
    QCOMPARE(rebaseResp.status, CommandStatus::Ok);
    QCOMPARE(rebaseResp.previousRevision, 1);
    QCOMPARE(rebaseResp.currentRevision, 2);
    QVERIFY(backend->hasTrack(QStringLiteral("V-staged")));
    QVERIFY(engine.pendingProposals().isEmpty());
}

void TestTimelineCommandEngine::testServerOversizedPayloadAndPipelining()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);
    TimelineCommandServer server(&engine);

    const QString defaultPath = TimelineCommandServer::defaultSocketPath(QStringLiteral("bangonpro-unit-check"));
    QVERIFY(defaultPath.endsWith(QStringLiteral(".sock")));

    const QString sockPath = QDir(QDir::tempPath()).filePath(QStringLiteral("bangonpro-limit-%1.sock").arg(QCoreApplication::applicationPid()));
    QString err;
    QVERIFY2(server.start(sockPath, &err), qPrintable(err));

    // 1. Pipelined two NDJSON requests in a single write.
    {
        QLocalSocket client;
        client.connectToServer(sockPath);
        QVERIFY(client.waitForConnected(2000));

        const QByteArray pipelined = QByteArray("{\"rpc_method\":\"ping\",\"request_id\":\"p1\"}\n"
                                                "{\"rpc_method\":\"get_state\",\"request_id\":\"p2\"}\n");
        client.write(pipelined);
        client.flush();

        QByteArray received;
        QElapsedTimer timer;
        timer.start();
        while (received.count('\n') < 2 && timer.elapsed() < 3000) {
            QCoreApplication::processEvents(QEventLoop::AllEvents, 20);
            if (client.bytesAvailable() > 0) {
                received.append(client.readAll());
            } else {
                client.waitForReadyRead(20);
                received.append(client.readAll());
            }
        }

        const QList<QByteArray> lines = received.split('\n');
        QVERIFY(lines.size() >= 2);
        const QJsonObject r1 = QJsonDocument::fromJson(lines.at(0)).object();
        const QJsonObject r2 = QJsonDocument::fromJson(lines.at(1)).object();
        QCOMPARE(r1.value(QStringLiteral("request_id")).toString(), QStringLiteral("p1"));
        QCOMPARE(r1.value(QStringLiteral("pong")).toBool(), true);
        QCOMPARE(r2.value(QStringLiteral("request_id")).toString(), QStringLiteral("p2"));
        QCOMPARE(r2.value(QStringLiteral("status")).toString(), QStringLiteral("ok"));
        client.disconnectFromServer();
    }

    // 2. Oversized payload (> 16 MiB) must be rejected with validation_error without crashing server.
    {
        QSignalSpy protoErrSpy(&server, &TimelineCommandServer::protocolError);
        QLocalSocket abusiveClient;
        QByteArray received;
        QObject::connect(&abusiveClient, &QLocalSocket::readyRead, &abusiveClient, [&abusiveClient, &received]() { received.append(abusiveClient.readAll()); });

        abusiveClient.connectToServer(sockPath);
        QVERIFY(abusiveClient.waitForConnected(2000));

        const QByteArray chunk(1024 * 1024, 'A');
        for (int i = 0; i < 17; ++i) {
            if (abusiveClient.state() != QLocalSocket::ConnectedState || received.contains('\n')) {
                break;
            }
            abusiveClient.write(chunk);
            abusiveClient.flush();
            QCoreApplication::processEvents(QEventLoop::AllEvents, 20);
        }

        QElapsedTimer timer;
        timer.start();
        while (!received.contains('\n') && timer.elapsed() < 3000) {
            QCoreApplication::processEvents(QEventLoop::AllEvents, 20);
            if (!abusiveClient.isOpen() && received.isEmpty()) {
                break;
            }
        }
        const QJsonObject errObj = QJsonDocument::fromJson(received.trimmed()).object();
        QCOMPARE(errObj.value(QStringLiteral("status")).toString(), QStringLiteral("validation_error"));
        QVERIFY(protoErrSpy.count() >= 1);
    }

    // 3. Server remains healthy for subsequent normal clients.
    {
        QLocalSocket healthyClient;
        healthyClient.connectToServer(sockPath);
        QVERIFY(healthyClient.waitForConnected(2000));
        healthyClient.write(QByteArray("{\"rpc_method\":\"ping\",\"request_id\":\"after-abuse\"}\n"));
        healthyClient.flush();

        QByteArray received;
        QElapsedTimer timer;
        timer.start();
        while (!received.contains('\n') && timer.elapsed() < 3000) {
            QCoreApplication::processEvents(QEventLoop::AllEvents, 20);
            if (healthyClient.bytesAvailable() > 0) {
                received.append(healthyClient.readAll());
            } else {
                healthyClient.waitForReadyRead(20);
                received.append(healthyClient.readAll());
            }
        }
        const QJsonObject okObj = QJsonDocument::fromJson(received.trimmed()).object();
        QCOMPARE(okObj.value(QStringLiteral("request_id")).toString(), QStringLiteral("after-abuse"));
        QCOMPARE(okObj.value(QStringLiteral("pong")).toBool(), true);
        healthyClient.disconnectFromServer();
    }

    server.stop();
}

void TestTimelineCommandEngine::testStageTwoOperationsAndSelectiveApproval()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);

    // Revision 0 -> 1: Seed tracks, media, clip, and caption
    TimelineCommandBatch seed = makeBaseBatch(QStringLiteral("req-s2-seed"), 0);
    TimelineOperation imp = makeOp(QStringLiteral("op-imp"), QStringLiteral("import_media"));
    imp.mediaRef = QStringLiteral("m-s2");
    imp.params.insert(QStringLiteral("path"), QStringLiteral("/media/s2.mov"));
    imp.params.insert(QStringLiteral("duration_frames"), 600);

    TimelineOperation t1 = makeOp(QStringLiteral("op-t1"), QStringLiteral("create_track"));
    t1.trackId = QStringLiteral("V1");
    TimelineOperation t2 = makeOp(QStringLiteral("op-t2"), QStringLiteral("create_track"));
    t2.trackId = QStringLiteral("V2");

    TimelineOperation place = makeOp(QStringLiteral("op-place"), QStringLiteral("place_clip"));
    place.mediaRef = QStringLiteral("m-s2");
    place.trackId = QStringLiteral("V1");
    place.clipId = QStringLiteral("clip-s2");
    place.frameRange = {0, 200, 0, 25, 1};

    TimelineOperation addCap = makeOp(QStringLiteral("op-cap-add"), QStringLiteral("add_caption"));
    addCap.frameRange = {0, 75, 0, 25, 1};
    addCap.params.insert(QStringLiteral("caption_id"), QStringLiteral("cap-1"));
    addCap.params.insert(QStringLiteral("text"), QStringLiteral("Initial Draft Line"));
    addCap.params.insert(QStringLiteral("speaker"), QStringLiteral("Host"));

    seed.operations = {imp, t1, t2, place, addCap};
    const TimelineCommandResponse rSeed = engine.executeBatch(seed);
    QVERIFY2(rSeed.status == CommandStatus::Ok, qPrintable(rSeed.errorMessage));
    QCOMPARE(engine.currentRevision(), 1);

    // Revision 1 -> 2: Apply mask, transition, lower third, clip speed, and update caption
    TimelineCommandBatch s2 = makeBaseBatch(QStringLiteral("req-s2-ops"), 1);

    TimelineOperation maskOp = makeOp(QStringLiteral("op-mask"), QStringLiteral("apply_mask"));
    maskOp.clipId = QStringLiteral("clip-s2");
    maskOp.params.insert(QStringLiteral("mask_id"), QStringLiteral("mask-roto-1"));
    maskOp.params.insert(QStringLiteral("mask_type"), QStringLiteral("matte_file"));
    maskOp.params.insert(QStringLiteral("matte_path"), QStringLiteral("/tmp/matte_alpha.png"));
    maskOp.params.insert(QStringLiteral("feather"), 6.0);
    maskOp.params.insert(QStringLiteral("expand"), 2.0);
    maskOp.params.insert(QStringLiteral("invert"), false);

    TimelineOperation trOp = makeOp(QStringLiteral("op-tr"), QStringLiteral("add_transition"));
    trOp.trackId = QStringLiteral("V2");
    trOp.params.insert(QStringLiteral("transition_id"), QStringLiteral("dissolve"));
    trOp.params.insert(QStringLiteral("a_track"), QStringLiteral("V1"));
    trOp.params.insert(QStringLiteral("b_track"), QStringLiteral("V2"));
    trOp.params.insert(QStringLiteral("in_frame"), 25);
    trOp.params.insert(QStringLiteral("out_frame"), 50);

    TimelineOperation ltOp = makeOp(QStringLiteral("op-lt"), QStringLiteral("add_lower_third"));
    ltOp.trackId = QStringLiteral("V2");
    ltOp.frameRange = {0, 100, 10, 25, 1};
    ltOp.params.insert(QStringLiteral("speaker_name"), QStringLiteral("Alex Rivera"));
    ltOp.params.insert(QStringLiteral("subtitle"), QStringLiteral("Executive Producer"));

    TimelineOperation spdOp = makeOp(QStringLiteral("op-spd"), QStringLiteral("set_clip_speed"));
    spdOp.clipId = QStringLiteral("clip-s2");
    spdOp.params.insert(QStringLiteral("speed_percent"), 200.0);
    spdOp.params.insert(QStringLiteral("pitch_compensate"), true);

    TimelineOperation updCap = makeOp(QStringLiteral("op-cap-upd"), QStringLiteral("update_caption"));
    updCap.params.insert(QStringLiteral("caption_id"), QStringLiteral("cap-1"));
    updCap.params.insert(QStringLiteral("text"), QStringLiteral("Final Approved Line"));

    s2.operations = {maskOp, trOp, ltOp, spdOp, updCap};
    const TimelineCommandResponse rS2 = engine.executeBatch(s2);
    QVERIFY2(rS2.status == CommandStatus::Ok, qPrintable(rS2.errorMessage));
    QCOMPARE(engine.currentRevision(), 2);

    const QJsonObject snap2 = backend->exportStateJson();
    QCOMPARE(snap2.value(QStringLiteral("masks")).toArray().size(), 1);
    QCOMPARE(snap2.value(QStringLiteral("transitions")).toArray().size(), 1);
    QCOMPARE(snap2.value(QStringLiteral("lower_thirds")).toArray().size(), 1);
    QCOMPARE(backend->clip(QStringLiteral("clip-s2"))->duration(), 100);
    QCOMPARE(backend->captions().first().text, QStringLiteral("Final Approved Line"));

    // Stage approval batch with 2 ops (delete_caption + add_marker) and selectively approve ONLY add_marker
    TimelineCommandBatch staged = makeBaseBatch(QStringLiteral("req-s2-selective"), 2, true, false);
    TimelineOperation delCap = makeOp(QStringLiteral("op-del-cap"), QStringLiteral("delete_caption"));
    delCap.params.insert(QStringLiteral("caption_id"), QStringLiteral("cap-1"));
    TimelineOperation mkr = makeOp(QStringLiteral("op-keep-mkr"), QStringLiteral("add_marker"));
    mkr.frameRange.timelineStart = 50;
    mkr.params.insert(QStringLiteral("label"), QStringLiteral("Approved Marker"));
    staged.operations = {delCap, mkr};

    QCOMPARE(engine.executeBatch(staged).status, CommandStatus::PendingApproval);
    const QSet<QString> accepted = {QStringLiteral("op-keep-mkr")};
    const TimelineCommandResponse rSel = engine.approveBatchWithSelection(QStringLiteral("req-s2-selective"), accepted, QStringLiteral("editor"));
    QVERIFY2(rSel.status == CommandStatus::Ok, qPrintable(rSel.errorMessage));
    QCOMPARE(engine.currentRevision(), 3);
    // Rejected delete_caption must NOT have removed the caption; accepted marker MUST exist
    QCOMPARE(backend->captions().size(), 1);
    QCOMPARE(backend->markers().size(), 1);

    // Undo restores state cleanly
    QCOMPARE(engine.undoLastTransaction().status, CommandStatus::Ok);
    QVERIFY(backend->markers().isEmpty());
}

void TestTimelineCommandEngine::testStaleProposalManualEditAndExplicitRebase()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);
    engine.setActiveContext(QStringLiteral("proj-bangonpro-01"), QStringLiteral("seq-main"));

    // Setup base sequence & track at revision 0 -> 1
    TimelineCommandBatch setup = makeBaseBatch(QStringLiteral("req-v11-setup"), 0, false, false);
    TimelineOperation opTrack = makeOp(QStringLiteral("op-t1"), QStringLiteral("create_track"));
    opTrack.trackId = QStringLiteral("V1");
    opTrack.params.insert(QStringLiteral("kind"), QStringLiteral("video"));
    setup.operations = {opTrack};
    QCOMPARE(engine.executeBatch(setup).status, CommandStatus::Ok);
    QCOMPARE(engine.currentRevision(), 1);

    // Stage an AI marker proposal at revision 1
    TimelineCommandBatch prop = makeBaseBatch(QStringLiteral("req-v11-stale"), 1, true, false);
    TimelineOperation mkr = makeOp(QStringLiteral("op-m1"), QStringLiteral("add_marker"));
    mkr.frameRange.timelineStart = 40;
    mkr.params.insert(QStringLiteral("label"), QStringLiteral("AI Cut Point"));
    prop.operations = {mkr};
    QCOMPARE(engine.executeBatch(prop).status, CommandStatus::PendingApproval);

    // Simulate a manual user edit advancing revision 1 -> 2
    engine.notifyExternalEdit(QStringLiteral("User nudged playhead/clip manually"));
    QCOMPARE(engine.currentRevision(), 2);

    // Inspect freshness report: StaleRevision, rebaseable because marker has no deleted clip refs
    const ProposalFreshnessReport report = engine.validateProposalFreshness(QStringLiteral("req-v11-stale"));
    QCOMPARE(report.status, ProposalFreshnessStatus::StaleRevision);
    QVERIFY(!report.fresh);
    QVERIFY(report.canRebase);
    QCOMPARE(report.baseRevision, 1);
    QCOMPARE(report.currentRevision, 2);

    // Default approval (rebase=false) MUST reject with RevisionConflict and keep proposal pending
    const TimelineCommandResponse conflictResp = engine.approveProposal(QStringLiteral("req-v11-stale"), false);
    QCOMPARE(conflictResp.status, CommandStatus::RevisionConflict);
    QCOMPARE(engine.pendingProposals().size(), 1);
    QVERIFY(backend->markers().isEmpty());

    // Explicit user rebase approval (rebase=true) succeeds cleanly
    const TimelineCommandResponse rebasedResp = engine.approveProposal(QStringLiteral("req-v11-stale"), true);
    QVERIFY2(rebasedResp.status == CommandStatus::Ok, qPrintable(rebasedResp.errorMessage));
    QCOMPARE(engine.currentRevision(), 3);
    QCOMPARE(backend->markers().size(), 1);
}

void TestTimelineCommandEngine::testContextSwitchAndDeletedEntityBlockRebase()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);
    engine.setActiveContext(QStringLiteral("proj-bangonpro-01"), QStringLiteral("seq-main"));

    // Create media, track V1, and clip-A
    TimelineCommandBatch init = makeBaseBatch(QStringLiteral("req-ctx-init"), 0, false, false);
    TimelineOperation imp = makeOp(QStringLiteral("op-imp"), QStringLiteral("import_media"));
    imp.mediaRef = QStringLiteral("m1");
    imp.params.insert(QStringLiteral("path"), QStringLiteral("/tmp/a.mov"));
    imp.params.insert(QStringLiteral("duration_frames"), 200);
    TimelineOperation trk = makeOp(QStringLiteral("op-trk"), QStringLiteral("create_track"));
    trk.trackId = QStringLiteral("V1");
    TimelineOperation plc = makeOp(QStringLiteral("op-plc"), QStringLiteral("place_clip"));
    plc.clipId = QStringLiteral("clip-A");
    plc.mediaRef = QStringLiteral("m1");
    plc.trackId = QStringLiteral("V1");
    plc.frameRange.inFrame = 0;
    plc.frameRange.outFrame = 100;
    plc.frameRange.timelineStart = 0;
    init.operations = {imp, trk, plc};
    QCOMPARE(engine.executeBatch(init).status, CommandStatus::Ok);
    QCOMPARE(engine.currentRevision(), 1);

    // Stage proposal referencing clip-A
    TimelineCommandBatch prop = makeBaseBatch(QStringLiteral("req-del-target"), 1, true, false);
    TimelineOperation trim = makeOp(QStringLiteral("op-trim"), QStringLiteral("trim_clip"));
    trim.clipId = QStringLiteral("clip-A");
    trim.frameRange.inFrame = 10;
    trim.frameRange.outFrame = 80;
    prop.operations = {trim};
    QCOMPARE(engine.executeBatch(prop).status, CommandStatus::PendingApproval);

    // Delete clip-A before user approves -> EntityConflict MUST block even explicit rebase!
    TimelineCommandBatch delBatch = makeBaseBatch(QStringLiteral("req-del-clip"), 1, false, false);
    TimelineOperation delOp = makeOp(QStringLiteral("op-del"), QStringLiteral("delete_clip"));
    delOp.clipId = QStringLiteral("clip-A");
    delBatch.operations = {delOp};
    QCOMPARE(engine.executeBatch(delBatch).status, CommandStatus::Ok);

    const ProposalFreshnessReport entityRep = engine.validateProposalFreshness(QStringLiteral("req-del-target"));
    QCOMPARE(entityRep.status, ProposalFreshnessStatus::EntityConflict);
    QVERIFY(!entityRep.canRebase);
    QVERIFY(entityRep.requiresRegenerate);
    QVERIFY(entityRep.missingReferencedClips.contains(QStringLiteral("clip-A")));
    QCOMPARE(engine.approveProposal(QStringLiteral("req-del-target"), true).status, CommandStatus::RevisionConflict);

    // Stage another proposal, then switch to a different project -> ContextMismatch blocks rebase!
    TimelineCommandBatch prop2 = makeBaseBatch(QStringLiteral("req-ctx-prop"), engine.currentRevision(), true, false);
    TimelineOperation mkr = makeOp(QStringLiteral("op-mkr"), QStringLiteral("add_marker"));
    mkr.frameRange.timelineStart = 10;
    mkr.params.insert(QStringLiteral("label"), QStringLiteral("Check"));
    prop2.operations = {mkr};
    QCOMPARE(engine.executeBatch(prop2).status, CommandStatus::PendingApproval);

    engine.setActiveContext(QStringLiteral("proj-other-02"), QStringLiteral("seq-other"));
    const ProposalFreshnessReport ctxRep = engine.validateProposalFreshness(QStringLiteral("req-ctx-prop"));
    QCOMPARE(ctxRep.status, ProposalFreshnessStatus::ContextMismatch);
    QVERIFY(!ctxRep.canRebase);
    QCOMPARE(engine.approveProposal(QStringLiteral("req-ctx-prop"), true).status, CommandStatus::RevisionConflict);
}

void TestTimelineCommandEngine::testPartialApprovalDependencyValidation()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);

    TimelineCommandBatch prop = makeBaseBatch(QStringLiteral("req-dep-01"), 0, true, false);
    TimelineOperation imp = makeOp(QStringLiteral("op-imp"), QStringLiteral("import_media"));
    imp.mediaRef = QStringLiteral("med-dep");
    imp.params.insert(QStringLiteral("path"), QStringLiteral("/tmp/dep.mov"));
    imp.params.insert(QStringLiteral("duration_frames"), 200);

    TimelineOperation trk = makeOp(QStringLiteral("op-trk"), QStringLiteral("create_track"));
    trk.trackId = QStringLiteral("V-dep");

    TimelineOperation plc = makeOp(QStringLiteral("op-plc"), QStringLiteral("place_clip"));
    plc.clipId = QStringLiteral("clip-dep");
    plc.mediaRef = QStringLiteral("med-dep");
    plc.trackId = QStringLiteral("V-dep");
    plc.frameRange.inFrame = 0;
    plc.frameRange.outFrame = 100;
    plc.frameRange.timelineStart = 0;

    TimelineOperation eff = makeOp(QStringLiteral("op-eff"), QStringLiteral("add_effect"));
    eff.clipId = QStringLiteral("clip-dep");
    eff.params.insert(QStringLiteral("effect_id"), QStringLiteral("brightness"));
    prop.operations = {imp, trk, plc, eff};

    QCOMPARE(engine.executeBatch(prop).status, CommandStatus::PendingApproval);

    // Selecting ONLY op-eff without op-plc MUST be rejected with clear dependency error
    const QSet<QString> brokenSelection = {QStringLiteral("op-eff")};
    const BatchDependencyAnalysis depReport = engine.analyzeProposalSelectionDependencies(QStringLiteral("req-dep-01"), brokenSelection);
    QVERIFY(!depReport.valid);
    QVERIFY(depReport.missingPrerequisiteOpIds.contains(QStringLiteral("op-plc")));

    const TimelineCommandResponse badResp = engine.approveBatchWithSelection(QStringLiteral("req-dep-01"), brokenSelection);
    QCOMPARE(badResp.status, CommandStatus::ValidationError);
    QCOMPARE(engine.currentRevision(), 0);
    QCOMPARE(engine.pendingProposals().size(), 1);

    // Selecting prerequisite chain {op-imp, op-trk, op-plc} (dropping optional op-eff) MUST succeed
    const QSet<QString> validSubset = {QStringLiteral("op-imp"), QStringLiteral("op-trk"), QStringLiteral("op-plc")};
    const TimelineCommandResponse okResp = engine.approveBatchWithSelection(QStringLiteral("req-dep-01"), validSubset);
    QVERIFY2(okResp.status == CommandStatus::Ok, qPrintable(okResp.errorMessage));
    QVERIFY(backend->hasClip(QStringLiteral("clip-dep")));
    QVERIFY(backend->clip(QStringLiteral("clip-dep"))->effects.isEmpty());
}

void TestTimelineCommandEngine::testIsolatedPreviewNeverMutatesLiveTimeline()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);

    TimelineCommandBatch prop = makeBaseBatch(QStringLiteral("req-prev-01"), 0, true, false);
    TimelineOperation imp = makeOp(QStringLiteral("op-imp"), QStringLiteral("import_media"));
    imp.mediaRef = QStringLiteral("med-prev");
    imp.params.insert(QStringLiteral("path"), QStringLiteral("/tmp/prev.mov"));
    imp.params.insert(QStringLiteral("duration_frames"), 300);
    TimelineOperation trk = makeOp(QStringLiteral("op-trk"), QStringLiteral("create_track"));
    trk.trackId = QStringLiteral("V-prev");
    TimelineOperation plc = makeOp(QStringLiteral("op-plc"), QStringLiteral("place_clip"));
    plc.clipId = QStringLiteral("clip-prev");
    plc.mediaRef = QStringLiteral("med-prev");
    plc.trackId = QStringLiteral("V-prev");
    plc.frameRange.inFrame = 0;
    plc.frameRange.outFrame = 150;
    plc.frameRange.timelineStart = 0;
    prop.operations = {imp, trk, plc};

    QCOMPARE(engine.executeBatch(prop).status, CommandStatus::PendingApproval);
    const QJsonObject snapBefore = engine.stateSnapshotJson();
    const qint64 revBefore = engine.currentRevision();
    const qint64 mutBefore = backend->mutationCounter();

    const QJsonObject preview = engine.previewPendingProposal(QStringLiteral("req-prev-01"));
    QVERIFY(preview.value(QStringLiteral("found")).toBool());
    QCOMPARE(preview.value(QStringLiteral("live_timeline_mutated")).toBool(true), false);
    QVERIFY(preview.value(QStringLiteral("can_apply")).toBool());
    const QJsonObject diff = preview.value(QStringLiteral("diff")).toObject();
    QVERIFY(diff.value(QStringLiteral("preview_isolated")).toBool());
    QCOMPARE(diff.value(QStringLiteral("clips_added")).toArray().size(), 1);
    QCOMPARE(diff.value(QStringLiteral("duration_delta")).toInt(), 150);

    // Live timeline revision, mutation counter, and full state snapshot MUST be strictly untouched!
    QCOMPARE(engine.currentRevision(), revBefore);
    QCOMPARE(backend->mutationCounter(), mutBefore);
    QCOMPARE(engine.stateSnapshotJson(), snapBefore);
    QVERIFY(!backend->hasClip(QStringLiteral("clip-prev")));
}

void TestTimelineCommandEngine::testMalformedPayloadAndControlCharFuzzing()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);

    const QVector<QByteArray> fuzzPayloads = {
        QByteArray(""),
        QByteArray("{not json"),
        QByteArray("[]"),
        QByteArray("null"),
        QByteArray("{\"api_version\":\"timeline_command_v1\",\"request_id\":\"bad\\u0000id\",\"project_id\":\"p\",\"sequence_id\":\"s\",\"expected_revision\":"
                   "0,\"actor\":{\"agent_id\":\"a\",\"role\":\"r\"},\"operations\":[{\"op_id\":\"1\",\"type\":\"add_marker\"}]}"),
        QByteArray("{\"api_version\":\"timeline_command_v1\",\"request_id\":\"r1\",\"project_id\":\"p\",\"sequence_id\":\"s\",\"expected_revision\":-5,"
                   "\"actor\":{\"agent_id\":\"a\",\"role\":\"r\"},\"operations\":[{\"op_id\":\"1\",\"type\":\"add_marker\"}]}"),
        QByteArray("{\"api_version\":\"timeline_command_v1\",\"request_id\":\"r2\",\"project_id\":\"p\",\"sequence_id\":\"s\",\"expected_revision\":0,"
                   "\"actor\":{\"agent_id\":\"a\",\"role\":\"r\"},\"operations\":[{\"op_id\":\"1\",\"type\":\"rm -rf /\"}]}"),
        QByteArray("{\"api_version\":\"timeline_command_v1\",\"request_id\":\"r3\",\"project_id\":\"p\",\"sequence_id\":\"s\",\"expected_revision\":0,"
                   "\"actor\":{\"agent_id\":\"a\",\"role\":\"r\"},\"operations\":[{\"op_id\":\"1\",\"type\":\"place_clip\",\"frame_range\":{\"in_frame\":200,"
                   "\"out_frame\":10,\"timeline_start\":-99}}]}"),
        QByteArray("{\"api_version\":\"timeline_command_v1\",\"request_id\":\"r4\",\"project_id\":\"p\",\"sequence_id\":\"s\",\"expected_revision\":0,"
                   "\"actor\":{\"agent_id\":\"a\",\"role\":\"r\"},\"operations\":[{\"op_id\":\"1\",\"type\":\"add_marker\",\"confidence\":999.0}]}"),
    };

    for (const QByteArray &payload : fuzzPayloads) {
        const QByteArray respBytes = engine.executeJson(payload);
        const QJsonObject respObj = QJsonDocument::fromJson(respBytes).object();
        QCOMPARE(respObj.value(QStringLiteral("status")).toString(), QStringLiteral("validation_error"));
    }
    QCOMPARE(engine.currentRevision(), 0);
    QVERIFY(backend->clips().isEmpty());
}

void TestTimelineCommandEngine::testLiveViewRpcAndPerStepUndo()
{
    auto backend = std::make_shared<InMemoryTimelineBackend>();
    TimelineCommandEngine engine(backend);
    TimelineCommandServer server(&engine);

    int playhead = 0;
    bool paused = false;
    bool stopped = false;
    server.setPlayheadProvider([&playhead]() { return playhead; });
    server.setLiveStateProvider([&paused, &stopped, &playhead]() {
        return QJsonObject{{QStringLiteral("paused"), paused}, {QStringLiteral("stopped"), stopped}, {QStringLiteral("playhead_frame"), playhead}};
    });
    QObject::connect(&server, &TimelineCommandServer::seekPlayheadRequested, &server, [&playhead](int f) { playhead = f; });
    QObject::connect(&server, &TimelineCommandServer::liveControlRequested, &server, [&paused, &stopped](const QString &act) {
        if (act == QLatin1String("live_pause")) {
            paused = true;
        } else if (act == QLatin1String("live_resume")) {
            paused = false;
        } else if (act == QLatin1String("live_stop")) {
            stopped = true;
        }
    });

    const QString sockPath =
        QDir(QDir::tempPath()).filePath(QStringLiteral("bangonpro-live-%1.sock").arg(QCoreApplication::applicationPid()));
    QString startErr;
    QVERIFY2(server.start(sockPath, &startErr), qPrintable(startErr));

    QLocalSocket sock;
    sock.connectToServer(sockPath);
    QVERIFY(sock.waitForConnected(2000));

    auto sendRpc = [&sock](const QJsonObject &obj) -> QJsonObject {
        sock.write(QJsonDocument(obj).toJson(QJsonDocument::Compact));
        sock.write("\n", 1);
        sock.flush();

        QByteArray received;
        QElapsedTimer timer;
        timer.start();
        while (!received.contains('\n') && timer.elapsed() < 3000) {
            QCoreApplication::processEvents(QEventLoop::AllEvents, 20);
            if (sock.bytesAvailable() > 0) {
                received.append(sock.readAll());
            } else {
                sock.waitForReadyRead(20);
                received.append(sock.readAll());
            }
        }
        const int nl = received.indexOf('\n');
        const QByteArray line = (nl >= 0) ? received.left(nl) : received;
        return QJsonDocument::fromJson(line).object();
    };

    // 1. Seek & get playhead
    const QJsonObject seekResp = sendRpc(QJsonObject{{QStringLiteral("rpc_method"), QStringLiteral("seek_playhead")},
                                                     {QStringLiteral("request_id"), QStringLiteral("seek-1")},
                                                     {QStringLiteral("frame"), 144}});
    QCOMPARE(seekResp.value(QStringLiteral("status")).toString(), QStringLiteral("ok"));
    QCOMPARE(seekResp.value(QStringLiteral("playhead_frame")).toInt(), 144);
    QCOMPARE(playhead, 144);

    // 2. Live pause / resume / stop controls
    sendRpc(QJsonObject{{QStringLiteral("rpc_method"), QStringLiteral("live_pause")}, {QStringLiteral("request_id"), QStringLiteral("p1")}});
    QVERIFY(paused);
    sendRpc(QJsonObject{{QStringLiteral("rpc_method"), QStringLiteral("live_resume")}, {QStringLiteral("request_id"), QStringLiteral("p2")}});
    QVERIFY(!paused);
    sendRpc(QJsonObject{{QStringLiteral("rpc_method"), QStringLiteral("live_stop")}, {QStringLiteral("request_id"), QStringLiteral("p3")}});
    QVERIFY(stopped);

    // 3. Two live step batches + "Undo last agent step" reverts exactly one step
    QSignalSpy frameSpy(&server, &TimelineCommandServer::batchAppliedAtFrame);
    TimelineCommandBatch step1 = makeBaseBatch(QStringLiteral("live-step-1"), 0);
    TimelineOperation m1 = makeOp(QStringLiteral("op-m1"), QStringLiteral("add_marker"));
    m1.frameRange.timelineStart = 60;
    m1.params.insert(QStringLiteral("label"), QStringLiteral("Step 1"));
    step1.operations.append(m1);
    QCOMPARE(sendRpc(TimelineCommandEngine::batchToJson(step1)).value(QStringLiteral("status")).toString(), QStringLiteral("ok"));

    TimelineCommandBatch step2 = makeBaseBatch(QStringLiteral("live-step-2"), 1);
    TimelineOperation m2 = makeOp(QStringLiteral("op-m2"), QStringLiteral("add_marker"));
    m2.frameRange.timelineStart = 240;
    m2.params.insert(QStringLiteral("label"), QStringLiteral("Step 2"));
    step2.operations.append(m2);
    QCOMPARE(sendRpc(TimelineCommandEngine::batchToJson(step2)).value(QStringLiteral("status")).toString(), QStringLiteral("ok"));

    QCOMPARE(frameSpy.count(), 2);
    QCOMPARE(frameSpy.at(0).at(3).toInt(), 60);
    QCOMPARE(frameSpy.at(1).at(3).toInt(), 240);
    QCOMPARE(backend->markers().size(), 2);

    // Undo reverts exactly Step 2, leaving Step 1 intact.
    const QJsonObject undoResp = sendRpc(QJsonObject{{QStringLiteral("rpc_method"), QStringLiteral("undo")}, {QStringLiteral("request_id"), QStringLiteral("u1")}});
    QCOMPARE(undoResp.value(QStringLiteral("status")).toString(), QStringLiteral("ok"));
    QCOMPARE(backend->markers().size(), 1);
    QCOMPARE(backend->markers().first().label, QStringLiteral("Step 1"));

    sock.disconnectFromServer();
    server.stop();
    QFile::remove(sockPath);
}

QTEST_MAIN(TestTimelineCommandEngine)
#include "test_timeline_command_engine.moc"
