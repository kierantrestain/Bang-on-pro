/*
    SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
    SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
*/

#include "KdenliveTimelineBridge.h"

#ifdef BANGONPRO_WITH_KDENLIVE_CORE

#include "assets/model/assetparametermodel.hpp"
#include "bin/bin.h"
#include "bin/clipcreator.hpp"
#include "bin/model/markerlistmodel.hpp"
#include "bin/model/subtitlemodel.hpp"
#include "bin/projectclip.h"
#include "bin/projectfolder.h"
#include "bin/projectitemmodel.h"
#include "core.h"
#include "doc/docundostack.hpp"
#include "doc/kdenlivedoc.h"
#include "effects/effectsrepository.hpp"
#include "jobs/abstracttask.h"
#include "effects/effectstack/model/abstracteffectitem.hpp"
#include "effects/effectstack/model/effectstackmodel.hpp"
#include "profiles/profilemodel.hpp"
#include "profiles/profilerepository.hpp"
#include "project/projectmanager.h"
#include "timeline2/model/timelinefunctions.hpp"
#include "timeline2/model/timelineitemmodel.hpp"
#include "utils/gentime.h"

#include <mlt++/MltProperties.h>

#include <QCoreApplication>
#include <QCryptographicHash>
#include <QDebug>
#include <QElapsedTimer>
#include <QFileInfo>
#include <QJsonDocument>
#include <QRegularExpression>
#include <QThread>
#include <QUuid>
#include <algorithm>
#include <cmath>
#include <numeric>

namespace BangOnPro {

namespace {

// V1.8: a frame number counted at srcNum/srcDen fps, expressed at dstNum/dstDen fps (exact integer
// arithmetic, rounded half up). 64-bit products cover multi-hour timelines at 120000/1001.
int rescaleFrame(qint64 frame, qint64 srcNum, qint64 srcDen, qint64 dstNum, qint64 dstDen)
{
    const qint64 num = frame * srcDen * dstNum;
    const qint64 den = srcNum * dstDen;
    if (den <= 0) {
        return static_cast<int>(frame);
    }
    return static_cast<int>(num >= 0 ? (2 * num + den) / (2 * den) : -((-2 * num + den) / (2 * den)));
}

void projectRate(int *num, int *den)
{
    *num = 25;
    *den = 1;
    if (Core::self() != nullptr && Core::self()->getCurrentProfile()) {
        const std::unique_ptr<ProfileModel> &profile = Core::self()->getCurrentProfile();
        if (profile->frame_rate_num() > 0 && profile->frame_rate_den() > 0) {
            *num = profile->frame_rate_num();
            *den = profile->frame_rate_den();
        }
    }
}

// V1.8: agents state the timebase of their frame numbers; the open project may run at another rate. A
// 25 fps draft applied unconverted to a 59.94 fps project played 2.4x short and cut at the wrong source
// frames. Every stated frame_range (and the frame-valued params the bridge reads) is converted to the
// project's exact rate before it touches the timeline. Placed clips keep their timeline contiguity: the
// clip end is converted on the timeline and the duration derived from it, so consecutive shots never
// gain a one-frame gap or overlap from rounding.
TimelineOperation toProjectTimebase(const TimelineOperation &op, int projNum, int projDen)
{
    const FrameRange &fr = op.frameRange;
    if (!fr.fpsExplicit || fr.fpsNum <= 0 || fr.fpsDen <= 0 || static_cast<qint64>(fr.fpsNum) * projDen == static_cast<qint64>(projNum) * fr.fpsDen) {
        return op;
    }
    TimelineOperation out = op;
    auto r = [&](qint64 f) { return rescaleFrame(f, fr.fpsNum, fr.fpsDen, projNum, projDen); };
    const bool placed = op.type == QLatin1String("place_clip") || op.type == QLatin1String("select_camera");
    if (placed && fr.outFrame >= fr.inFrame) {
        const int start = r(fr.timelineStart);
        const int end = r(static_cast<qint64>(fr.timelineStart) + (fr.outFrame - fr.inFrame + 1));
        const int dur = qMax(1, end - start);
        out.frameRange.timelineStart = start;
        out.frameRange.inFrame = r(fr.inFrame);
        out.frameRange.outFrame = out.frameRange.inFrame + dur - 1;
    } else {
        out.frameRange.timelineStart = r(fr.timelineStart);
        out.frameRange.inFrame = r(fr.inFrame);
        out.frameRange.outFrame = fr.outFrame >= fr.inFrame ? r(static_cast<qint64>(fr.outFrame) + 1) - 1 : r(fr.outFrame);
    }
    out.frameRange.fpsNum = projNum;
    out.frameRange.fpsDen = projDen;
    for (const QString &key : {QStringLiteral("frame"), QStringLiteral("in_frame"), QStringLiteral("out_frame"), QStringLiteral("split_frame")}) {
        if (out.params.contains(key) && out.params.value(key).isDouble()) {
            out.params.insert(key, r(std::llround(out.params.value(key).toDouble())));
        }
    }
    if (out.params.contains(QStringLiteral("duration_frames")) && out.params.value(QStringLiteral("duration_frames")).isDouble()) {
        const qint64 d = std::llround(out.params.value(QStringLiteral("duration_frames")).toDouble());
        out.params.insert(QStringLiteral("duration_frames"), d > 0 ? qMax(1, r(d)) : r(d));
    }
    return out;
}

QString firstNonEmptyString(const QJsonObject &params, const QStringList &keys)
{
    for (const QString &key : keys) {
        const QJsonValue v = params.value(key);
        if (v.isString()) {
            const QString s = v.toString().trimmed();
            if (!s.isEmpty()) {
                return s;
            }
        }
    }
    return {};
}

QString jsonValueToParamString(const QJsonValue &val)
{
    if (val.isString()) {
        return val.toString();
    }
    if (val.isBool()) {
        return val.toBool() ? QStringLiteral("1") : QStringLiteral("0");
    }
    if (val.isDouble()) {
        return QString::number(val.toDouble(), 'g', 12);
    }
    if (val.isObject()) {
        return QString::fromUtf8(QJsonDocument(val.toObject()).toJson(QJsonDocument::Compact));
    }
    if (val.isArray()) {
        return QString::fromUtf8(QJsonDocument(val.toArray()).toJson(QJsonDocument::Compact));
    }
    return {};
}

} // namespace

KdenliveTimelineBridge::KdenliveTimelineBridge(std::shared_ptr<TimelineItemModel> explicitTimeline)
    : m_explicitTimeline(std::move(explicitTimeline))
{
}

QString KdenliveTimelineBridge::backendName() const
{
    return QStringLiteral("kdenlive_core");
}

void KdenliveTimelineBridge::setTimelineOverride(std::shared_ptr<TimelineItemModel> timeline)
{
    m_explicitTimeline = std::move(timeline);
}

void KdenliveTimelineBridge::clearAliases()
{
    m_mediaAliases.clear();
    m_trackAliases.clear();
    m_clipAliases.clear();
    m_mediaAliasesBackup.clear();
    m_trackAliasesBackup.clear();
    m_clipAliasesBackup.clear();
}

QString KdenliveTimelineBridge::currentProjectId() const
{
    if (!Core::self()) {
        return {};
    }
    KdenliveDoc *doc = Core::self()->currentDoc();
    if (doc != nullptr) {
        const QString bopUuid = doc->getDocumentProperty(QStringLiteral("bangonpro.project_uuid")).trimmed();
        if (!bopUuid.isEmpty()) {
            return bopUuid;
        }
        const QUuid docUuid = doc->uuid();
        if (!docUuid.isNull()) {
            return docUuid.toString(QUuid::WithoutBraces);
        }
        const QString docId = doc->getDocumentProperty(QStringLiteral("documentid")).trimmed();
        if (!docId.isEmpty()) {
            return docId;
        }
        const QString prefixedDocId = doc->getDocumentProperty(QStringLiteral("kdenlive:docproperties.documentid")).trimmed();
        if (!prefixedDocId.isEmpty()) {
            return prefixedDocId;
        }
        const QString urlStr = doc->url().toLocalFile().trimmed();
        if (!urlStr.isEmpty()) {
            return urlStr;
        }
    }
    return {};
}

QString KdenliveTimelineBridge::currentSequenceId() const
{
    if (!Core::self()) {
        return {};
    }
    if (KdenliveDoc *doc = Core::self()->currentDoc(); doc != nullptr) {
        if (!doc->activeUuid.isNull()) {
            return doc->activeUuid.toString(QUuid::WithoutBraces);
        }
    }
    return {};
}

TimelineStateFingerprint KdenliveTimelineBridge::captureStateFingerprint(const QString &sequenceId) const
{
    TimelineStateFingerprint fp;
    fp.projectId = currentProjectId();
    fp.sequenceId = sequenceId.trimmed().isEmpty() ? currentSequenceId() : sequenceId.trimmed();

    std::shared_ptr<TimelineItemModel> timeline = resolveTimeline(fp.sequenceId);
    if (!timeline) {
        fp.valid = false;
        return fp;
    }

    QVector<QPair<int, int>> orderedTracks;
    const auto allTrackIds = timeline->getAllTracksIds();
    orderedTracks.reserve(static_cast<int>(allTrackIds.size()));
    for (int tid : allTrackIds) {
        orderedTracks.append({timeline->getTrackPosition(tid), tid});
    }
    std::sort(orderedTracks.begin(), orderedTracks.end(), [](const QPair<int, int> &a, const QPair<int, int> &b) { return a.first < b.first; });

    QSet<int> seenClipIds;
    for (const auto &pair : orderedTracks) {
        const int tid = pair.second;
        const QString tidStr = QString::number(tid);
        const QString tag = timeline->getTrackTagById(tid);
        const QString kind = timeline->isAudioTrack(tid) ? QStringLiteral("audio") : QStringLiteral("video");
        fp.trackIds.append(tidStr);
        fp.trackSignatures.insert(tidStr, QStringLiteral("%1|%2|%3").arg(kind, tag).arg(pair.first));
        if (!tag.isEmpty()) {
            fp.trackSignatures.insert(tag, QStringLiteral("%1|%2|%3").arg(kind, tidStr).arg(pair.first));
        }

        const auto items = timeline->getItemsInRange(tid, 0, -1, false);
        for (int itemId : items) {
            if (!timeline->isClip(itemId) || seenClipIds.contains(itemId)) {
                continue;
            }
            seenClipIds.insert(itemId);
            const QString cidStr = QString::number(itemId);
            const int pos = timeline->getClipPosition(itemId);
            const int inFrame = timeline->getClipIn(itemId);
            const int dur = timeline->getClipPlaytime(itemId);
            const QString binId = timeline->getClipBinId(itemId);
            fp.clipIds.append(cidStr);
            fp.clipSignatures.insert(cidStr, QStringLiteral("%1|%2|%3|%4|%5").arg(tid).arg(pos).arg(inFrame).arg(dur).arg(binId));
        }
    }

    // Include reverse alias entries so logical IDs created by previous AI batches are also tracked.
    for (auto it = m_trackAliases.cbegin(); it != m_trackAliases.cend(); ++it) {
        if (timeline->isTrack(it.value())) {
            const QString aliasSig = fp.trackSignatures.value(QString::number(it.value()));
            if (!aliasSig.isEmpty()) {
                fp.trackSignatures.insert(it.key(), aliasSig);
            }
        }
    }
    for (auto it = m_clipAliases.cbegin(); it != m_clipAliases.cend(); ++it) {
        if (timeline->isClip(it.value())) {
            const QString aliasSig = fp.clipSignatures.value(QString::number(it.value()));
            if (!aliasSig.isEmpty()) {
                fp.clipSignatures.insert(it.key(), aliasSig);
            }
        }
    }

    fp.trackIds.sort();
    fp.clipIds.sort();

    QCryptographicHash hasher(QCryptographicHash::Sha256);
    hasher.addData(QByteArrayLiteral("proj="));
    hasher.addData(fp.projectId.toUtf8());
    hasher.addData(QByteArrayLiteral("\nseq="));
    hasher.addData(fp.sequenceId.toUtf8());
    for (auto it = fp.trackSignatures.cbegin(); it != fp.trackSignatures.cend(); ++it) {
        hasher.addData(QByteArrayLiteral("\nt="));
        hasher.addData(it.key().toUtf8());
        hasher.addData(QByteArrayLiteral(":"));
        hasher.addData(it.value().toUtf8());
    }
    for (auto it = fp.clipSignatures.cbegin(); it != fp.clipSignatures.cend(); ++it) {
        hasher.addData(QByteArrayLiteral("\nc="));
        hasher.addData(it.key().toUtf8());
        hasher.addData(QByteArrayLiteral(":"));
        hasher.addData(it.value().toUtf8());
    }
    fp.digest = QString::fromLatin1(hasher.result().toHex());
    fp.valid = true;
    return fp;
}

QJsonObject KdenliveTimelineBridge::captureReadOnlyStateJson(const QString &sequenceId) const
{
    const QString seqId =
        sequenceId.trimmed().isEmpty() ? (currentSequenceId().isEmpty() ? QStringLiteral("seq_main") : currentSequenceId()) : sequenceId.trimmed();
    std::shared_ptr<TimelineItemModel> timeline = resolveTimeline(seqId);
    if (!timeline) {
        return {};
    }

    QJsonObject root;
    root.insert(QStringLiteral("active_sequence_id"), seqId);

    QJsonArray sequencesArr;
    QJsonObject seqObj;
    seqObj.insert(QStringLiteral("sequence_id"), seqId);
    seqObj.insert(QStringLiteral("name"), QStringLiteral("Active Sequence"));
    // V1.8: the exact rational rate (60000/1001, never a rounded 60/1) and the real frame size.
    int fpsNum = 25;
    int fpsDen = 1;
    projectRate(&fpsNum, &fpsDen);
    int frameWidth = 1920;
    int frameHeight = 1080;
    if (Core::self() != nullptr && Core::self()->getCurrentProfile()) {
        frameWidth = qMax(1, Core::self()->getCurrentProfile()->width());
        frameHeight = qMax(1, Core::self()->getCurrentProfile()->height());
    }
    seqObj.insert(QStringLiteral("fps_num"), fpsNum);
    seqObj.insert(QStringLiteral("fps_den"), fpsDen);
    seqObj.insert(QStringLiteral("width"), frameWidth);
    seqObj.insert(QStringLiteral("height"), frameHeight);
    sequencesArr.append(seqObj);
    root.insert(QStringLiteral("sequences"), sequencesArr);

    QJsonArray mediaArr;
    QSet<QString> addedMedia;
    if (Core::self() && Core::self()->projectItemModel()) {
        const auto binIds = Core::self()->projectItemModel()->getAllClipIds();
        for (const QString &bid : binIds) {
            auto binClip = Core::self()->projectItemModel()->getClipByBinID(bid);
            if (!binClip) {
                continue;
            }
            const QString srcPath = binClip->url();
            if (srcPath.isEmpty()) {
                continue;
            }
            QJsonObject m;
            m.insert(QStringLiteral("media_ref"), bid);
            m.insert(QStringLiteral("source_path"), srcPath);
            m.insert(QStringLiteral("name"), binClip->clipName());
            m.insert(QStringLiteral("media_type"), QStringLiteral("av"));
            m.insert(QStringLiteral("duration_frames"), static_cast<int>(binClip->frameDuration()));
            mediaArr.append(m);
            addedMedia.insert(bid);
        }
    }

    QJsonArray tracksArr;
    QJsonArray clipsArr;
    QVector<QPair<int, int>> orderedTracks;
    for (int tid : timeline->getAllTracksIds()) {
        orderedTracks.append({timeline->getTrackPosition(tid), tid});
    }
    std::sort(orderedTracks.begin(), orderedTracks.end(), [](const QPair<int, int> &a, const QPair<int, int> &b) { return a.first < b.first; });

    QSet<int> seenClipIds;
    int vIdx = 1;
    int aIdx = 1;
    for (const auto &pair : orderedTracks) {
        const int tid = pair.second;
        const bool isAudio = timeline->isAudioTrack(tid);
        const QString tag = timeline->getTrackTagById(tid);
        const QString logicalTag = !tag.isEmpty() ? tag : (isAudio ? QStringLiteral("A%1").arg(aIdx) : QStringLiteral("V%1").arg(vIdx));
        if (isAudio) {
            ++aIdx;
        } else {
            ++vIdx;
        }

        QJsonObject t;
        t.insert(QStringLiteral("track_id"), logicalTag);
        t.insert(QStringLiteral("sequence_id"), seqId);
        t.insert(QStringLiteral("name"), logicalTag);
        t.insert(QStringLiteral("kind"), isAudio ? QStringLiteral("audio") : QStringLiteral("video"));
        t.insert(QStringLiteral("index"), pair.first);
        tracksArr.append(t);

        const auto items = timeline->getItemsInRange(tid, 0, -1, false);
        for (int itemId : items) {
            if (!timeline->isClip(itemId) || seenClipIds.contains(itemId)) {
                continue;
            }
            seenClipIds.insert(itemId);
            const int pos = timeline->getClipPosition(itemId);
            const int inFrame = timeline->getClipIn(itemId);
            const int dur = qMax(1, timeline->getClipPlaytime(itemId));
            const QString binId = timeline->getClipBinId(itemId);

            if (!binId.isEmpty() && !addedMedia.contains(binId)) {
                QJsonObject m;
                m.insert(QStringLiteral("media_ref"), binId);
                m.insert(QStringLiteral("name"), timeline->getClipName(itemId));
                m.insert(QStringLiteral("duration_frames"), inFrame + dur);
                mediaArr.append(m);
                addedMedia.insert(binId);
            }

            QJsonObject fr;
            fr.insert(QStringLiteral("in_frame"), inFrame);
            fr.insert(QStringLiteral("out_frame"), inFrame + dur);
            fr.insert(QStringLiteral("timeline_start"), pos);

            QJsonObject c;
            c.insert(QStringLiteral("clip_id"), QString::number(itemId));
            c.insert(QStringLiteral("sequence_id"), seqId);
            c.insert(QStringLiteral("track_id"), logicalTag);
            c.insert(QStringLiteral("media_ref"), binId);
            c.insert(QStringLiteral("name"), timeline->getClipName(itemId));
            c.insert(QStringLiteral("frame_range"), fr);
            clipsArr.append(c);
        }
    }

    root.insert(QStringLiteral("media_bin"), mediaArr);
    root.insert(QStringLiteral("tracks"), tracksArr);
    root.insert(QStringLiteral("clips"), clipsArr);
    root.insert(QStringLiteral("captions"), QJsonArray{});
    root.insert(QStringLiteral("markers"), QJsonArray{});
    root.insert(QStringLiteral("masks"), QJsonArray{});
    root.insert(QStringLiteral("transitions"), QJsonArray{});
    root.insert(QStringLiteral("lower_thirds"), QJsonArray{});
    root.insert(QStringLiteral("camera_selections"), QJsonArray{});
    root.insert(QStringLiteral("sync_groups"), QJsonArray{});
    root.insert(QStringLiteral("export_requests"), QJsonArray{});
    return root;
}

std::shared_ptr<TimelineItemModel> KdenliveTimelineBridge::resolveTimeline(const QString &sequenceId) const
{
    if (m_explicitTimeline) {
        return m_explicitTimeline;
    }
    if (!Core::self()) {
        return nullptr;
    }
    if (KdenliveDoc *doc = Core::self()->currentDoc(); doc != nullptr && !sequenceId.isEmpty()) {
        const QUuid seqUuid(sequenceId);
        if (!seqUuid.isNull()) {
            if (auto seqTimeline = doc->getTimeline(seqUuid, true)) {
                return seqTimeline;
            }
        }
    }
    if (ProjectManager *pm = Core::self()->projectManager(); pm != nullptr) {
        return pm->getTimeline();
    }
    return nullptr;
}

bool KdenliveTimelineBridge::resolveTrackId(const std::shared_ptr<TimelineItemModel> &timeline, const QString &rawTrackId, int *trackIdOut) const
{
    const QString key = rawTrackId.trimmed();
    if (key.isEmpty() || !timeline) {
        return false;
    }
    if (m_trackAliases.contains(key)) {
        const int mapped = m_trackAliases.value(key);
        if (timeline->isTrack(mapped)) {
            *trackIdOut = mapped;
            return true;
        }
    }
    bool ok = false;
    const int numeric = key.toInt(&ok);
    if (ok && timeline->isTrack(numeric)) {
        *trackIdOut = numeric;
        return true;
    }
    // Auto-resolve standard logical track labels (V1, V2, A1, A2, ...) against existing Kdenlive tracks
    static const QRegularExpression kLogicalTrackRe(QStringLiteral("^([VA])(\\d+)$"), QRegularExpression::CaseInsensitiveOption);
    const QRegularExpressionMatch match = kLogicalTrackRe.match(key);
    if (match.hasMatch()) {
        const QString normalized = match.captured(1).toUpper() + match.captured(2);
        const bool wantAudio = (match.captured(1).toUpper() == QStringLiteral("A"));
        for (int tid : timeline->getAllTracksIds()) {
            if (timeline->isAudioTrack(tid) == wantAudio && timeline->getTrackTagById(tid).compare(normalized, Qt::CaseInsensitive) == 0) {
                *trackIdOut = tid;
                return true;
            }
        }
        const int logicalIndex = qMax(1, match.captured(2).toInt()) - 1;
        QVector<QPair<int, int>> matchingTracks;
        for (int tid : timeline->getAllTracksIds()) {
            if (timeline->isAudioTrack(tid) == wantAudio) {
                matchingTracks.append({timeline->getTrackPosition(tid), tid});
            }
        }
        // In Kdenlive, video tracks increase upward (V1 = lowest video pos) while audio tracks increase downward (A1 = highest audio pos).
        std::sort(matchingTracks.begin(), matchingTracks.end(),
                  [wantAudio](const QPair<int, int> &a, const QPair<int, int> &b) { return wantAudio ? (a.first > b.first) : (a.first < b.first); });
        if (!matchingTracks.isEmpty()) {
            const int clampedIdx = qMin(logicalIndex, matchingTracks.size() - 1);
            *trackIdOut = matchingTracks.at(clampedIdx).second;
            return true;
        }
    }
    return false;
}

bool KdenliveTimelineBridge::resolveClipId(const std::shared_ptr<TimelineItemModel> &timeline, const QString &rawClipId, int *clipIdOut) const
{
    const QString key = rawClipId.trimmed();
    if (key.isEmpty() || !timeline) {
        return false;
    }
    if (m_clipAliases.contains(key)) {
        const int mapped = m_clipAliases.value(key);
        if (timeline->isClip(mapped)) {
            *clipIdOut = mapped;
            return true;
        }
    }
    bool ok = false;
    const int numeric = key.toInt(&ok);
    if (ok && timeline->isClip(numeric)) {
        *clipIdOut = numeric;
        return true;
    }
    return false;
}

QString KdenliveTimelineBridge::resolveBinId(const QString &rawMediaRef) const
{
    const QString key = rawMediaRef.trimmed();
    if (m_mediaAliases.contains(key)) {
        return m_mediaAliases.value(key);
    }
    return key;
}

void KdenliveTimelineBridge::composeUndoRedo(Fun localUndo, Fun localRedo)
{
    Fun prevUndo = m_txUndo;
    // V1.8: every step is undone (and redone) even when another step's function reports failure. With
    // `v && prevUndo()` one false stopped the chain and every earlier step stayed applied - a partial rollback
    // reported only as "one or more undo lambdas returned false" (in-app test: a second marker on the same frame).
    m_txUndo = [prevUndo = std::move(prevUndo), localUndo = std::move(localUndo)]() {
        const bool v = localUndo ? localUndo() : true;
        const bool rest = prevUndo ? prevUndo() : true;
        return v && rest;
    };
    Fun prevRedo = m_txRedo;
    m_txRedo = [prevRedo = std::move(prevRedo), localRedo = std::move(localRedo)]() {
        const bool v = prevRedo ? prevRedo() : true;
        const bool local = localRedo ? localRedo() : true;
        return v && local;
    };
}

namespace {
// What Kdenlive's own "Switch to clip profile" action does (KdenliveDoc::slotSwitchProfile is a private slot),
// with public calls: keep proxy, audio-thumbnail and transcode jobs, set the profile, reload the producers.
// The Bin's "Switch to clip profile?" question, if still showing, has now been answered: it is hidden.
void switchProjectProfile(const QString &profilePath)
{
    Core::self()->taskManager.slotCancelJobs(false, {AbstractTask::PROXYJOB, AbstractTask::AUDIOTHUMBJOB, AbstractTask::TRANSCODEJOB});
    Core::self()->setCurrentProfile(profilePath);
    Core::self()->currentDoc()->resetProfile(false);
    if (Bin *bin = Core::self()->bin()) {
        bin->hideMessage(BinMessage::BinCategory::ProfileMessage);
    }
}
} // namespace

void KdenliveTimelineBridge::prepareBatch(const TimelineCommandBatch &batch)
{
    // V1.8 (in-app test on 4K 59.94 footage): an agent's cut built on an empty project landed on four extra tracks
    // of the current sequence while an empty "AI Sequence" was opened, and the project stayed at Kdenlive's default
    // HD 1080p 25 fps (cuts rounded to 25 fps frames clipped a word). When the batch creates a sequence and the
    // current one is empty, the project takes the requested format (Kdenlive's own "Switch to clip profile") and
    // the batch fills the current sequence. With an edit already on the timeline nothing changes here.
    m_adoptCurrentSequence = false;
    m_profileBeforeBatch.clear();
    m_batchWidth = 0;
    m_batchHeight = 0;
    m_batchFpsNum = 0;
    m_batchFpsDen = 1;
    const TimelineOperation *create = nullptr;
    for (const TimelineOperation &op : batch.operations) {
        if (op.type == QStringLiteral("create_sequence")) {
            create = &op;
            break;
        }
    }
    if (create == nullptr || !Core::self() || !Core::self()->currentDoc()) {
        return;
    }
    m_batchWidth = create->params.value(QStringLiteral("width")).toInt();
    m_batchHeight = create->params.value(QStringLiteral("height")).toInt();
    m_batchFpsNum = create->params.value(QStringLiteral("fps_num")).toInt();
    m_batchFpsDen = qMax(1, create->params.value(QStringLiteral("fps_den")).toInt(1));

    const std::shared_ptr<TimelineItemModel> active = resolveTimeline(batch.sequenceId);
    if (!active || active->getClipsCount() > 0) {
        return;
    }
    m_adoptCurrentSequence = true;

    const int wantW = m_batchWidth;
    const int wantH = m_batchHeight;
    const int wantNum = m_batchFpsNum;
    const int wantDen = m_batchFpsDen;
    const std::unique_ptr<ProfileModel> &current = Core::self()->getCurrentProfile();
    if (wantW <= 0 || wantH <= 0 || wantNum <= 0 || !current) {
        return;
    }
    const bool differs = current->width() != wantW || current->height() != wantH ||
                         qint64(current->frame_rate_num()) * wantDen != qint64(wantNum) * current->frame_rate_den();
    if (!differs) {
        return;
    }
    ProfileParam wanted(current.get());
    wanted.m_description.clear(); // profiles match on description first
    wanted.m_path.clear();
    wanted.m_width = wantW;
    wanted.m_height = wantH;
    wanted.m_frame_rate_num = wantNum;
    wanted.m_frame_rate_den = wantDen;
    wanted.m_fps = double(wantNum) / wantDen;
    wanted.m_progressive = true;
    wanted.m_sample_aspect_num = 1;
    wanted.m_sample_aspect_den = 1;
    const int g = std::gcd(wantW, wantH);
    wanted.m_display_aspect_num = wantW / g;
    wanted.m_display_aspect_den = wantH / g;
    const QString match = ProfileRepository::get()->findMatchingProfile(&wanted);
    if (match.isEmpty()) {
        qWarning() << "Bang On Pro: no installed Kdenlive profile is" << wantW << "x" << wantH << "at" << wantNum << "/" << wantDen
                   << "- the project keeps its format and frame ranges are converted";
        return;
    }
    m_profileBeforeBatch = current->path();
    switchProjectProfile(match);
    // The switch reloads every bin clip; clips must be ready before the batch places them.
    waitForBinClipsReady(30000);
}

void KdenliveTimelineBridge::waitForBinClipsReady(int timeoutMs) const
{
    const std::shared_ptr<ProjectItemModel> binModel = Core::self()->projectItemModel();
    if (!binModel) {
        return;
    }
    QElapsedTimer timer;
    timer.start();
    while (timer.elapsed() < timeoutMs) {
        bool ready = true;
        for (const QString &id : binModel->getAllClipIds()) {
            const std::shared_ptr<ProjectClip> clip = binModel->getClipByBinID(id);
            if (clip && (clip->isReloading || !clip->statusReady())) {
                ready = false;
                break;
            }
        }
        if (ready) {
            return;
        }
        QCoreApplication::processEvents(QEventLoop::AllEvents, 50);
        QThread::msleep(20);
    }
    qWarning() << "Bang On Pro: bin clips still reloading after the profile switch; continuing";
}

int KdenliveTimelineBridge::existingLogicalTrack(const std::shared_ptr<TimelineItemModel> &timeline, const QString &label) const
{
    // The existing track a logical label (V1, V2, A1, ...) names, at exactly that index (no clamping): V1 is the
    // lowest video track, A1 the audio track nearest the video.
    static const QRegularExpression kLogical(QStringLiteral("^([VA])(\\d+)$"), QRegularExpression::CaseInsensitiveOption);
    const QRegularExpressionMatch m = kLogical.match(label.trimmed());
    if (!timeline || !m.hasMatch()) {
        return -1;
    }
    const bool wantAudio = m.captured(1).toUpper() == QStringLiteral("A");
    const int index = m.captured(2).toInt() - 1;
    QVector<QPair<int, int>> tracks;
    for (int tid : timeline->getAllTracksIds()) {
        if (timeline->isAudioTrack(tid) == wantAudio) {
            tracks.append({timeline->getTrackPosition(tid), tid});
        }
    }
    std::sort(tracks.begin(), tracks.end(), [wantAudio](const QPair<int, int> &a, const QPair<int, int> &b) { return wantAudio ? (a.first > b.first) : (a.first < b.first); });
    return (index >= 0 && index < tracks.size()) ? tracks.at(index).second : -1;
}

bool KdenliveTimelineBridge::beginTransaction(const QString &label, QString *errorOut)
{
    Q_UNUSED(label);
    if (m_inTransaction) {
        if (errorOut != nullptr) {
            *errorOut = QStringLiteral("A transaction is already active on KdenliveTimelineBridge");
        }
        return false;
    }
    if (!Core::self()) {
        if (errorOut != nullptr) {
            *errorOut = QStringLiteral("Kdenlive Core singleton is not initialized");
        }
        return false;
    }

    m_txUndo = []() { return true; };
    m_txRedo = []() { return true; };
    m_mediaAliasesBackup = m_mediaAliases;
    m_trackAliasesBackup = m_trackAliases;
    m_clipAliasesBackup = m_clipAliases;
    m_inTransaction = true;
    return true;
}

bool KdenliveTimelineBridge::commitTransaction(const QString &label, QString *errorOut)
{
    if (!m_inTransaction) {
        if (errorOut != nullptr) {
            *errorOut = QStringLiteral("No active Kdenlive transaction to commit");
        }
        return false;
    }
    if (!Core::self()) {
        if (errorOut != nullptr) {
            *errorOut = QStringLiteral("Kdenlive Core singleton is unavailable during commit");
        }
        return false;
    }

    const QString undoText = label.trimmed().isEmpty() ? QStringLiteral("Bang On Pro AI Edit Batch") : label;
    Core::self()->pushUndo(m_txUndo, m_txRedo, undoText);

    m_txUndo = Fun();
    m_txRedo = Fun();
    m_mediaAliasesBackup.clear();
    m_trackAliasesBackup.clear();
    m_clipAliasesBackup.clear();
    m_inTransaction = false;
    m_adoptCurrentSequence = false;
    m_profileBeforeBatch.clear(); // the batch is kept, and so is the format it switched to
    return true;
}

bool KdenliveTimelineBridge::rollbackTransaction(QString *errorOut)
{
    if (!m_inTransaction) {
        if (errorOut != nullptr) {
            *errorOut = QStringLiteral("No active Kdenlive transaction to roll back");
        }
        return false;
    }

    bool ok = true;
    if (m_txUndo) {
        ok = m_txUndo();
    }
    if (!m_profileBeforeBatch.isEmpty() && Core::self() && Core::self()->currentDoc()) {
        // the batch switched an empty project to its footage's format; a rolled-back batch leaves it as it was
        switchProjectProfile(m_profileBeforeBatch);
    }
    m_profileBeforeBatch.clear();
    m_adoptCurrentSequence = false;

    m_mediaAliases = m_mediaAliasesBackup;
    m_trackAliases = m_trackAliasesBackup;
    m_clipAliases = m_clipAliasesBackup;
    m_mediaAliasesBackup.clear();
    m_trackAliasesBackup.clear();
    m_clipAliasesBackup.clear();
    m_txUndo = Fun();
    m_txRedo = Fun();
    m_inTransaction = false;

    if (!ok && errorOut != nullptr) {
        *errorOut = QStringLiteral("One or more Kdenlive rollback undo lambdas returned false");
    }
    return ok;
}

bool KdenliveTimelineBridge::canNativeUndo() const
{
    if (!Core::self() || !Core::self()->projectManager() || !Core::self()->projectManager()->current()) {
        return false;
    }
    const std::shared_ptr<DocUndoStack> stack = Core::self()->undoStack();
    return stack && stack->canUndo();
}

bool KdenliveTimelineBridge::canNativeRedo() const
{
    if (!Core::self() || !Core::self()->projectManager() || !Core::self()->projectManager()->current()) {
        return false;
    }
    const std::shared_ptr<DocUndoStack> stack = Core::self()->undoStack();
    return stack && stack->canRedo();
}

bool KdenliveTimelineBridge::nativeUndo(QString *errorOut)
{
    if (!Core::self() || !Core::self()->projectManager() || !Core::self()->projectManager()->current()) {
        if (errorOut != nullptr) {
            *errorOut = QStringLiteral("Kdenlive project document is not initialized");
        }
        return false;
    }
    const std::shared_ptr<DocUndoStack> stack = Core::self()->undoStack();
    if (!stack || !stack->canUndo()) {
        if (errorOut != nullptr) {
            *errorOut = QStringLiteral("Kdenlive DocUndoStack has no command to undo");
        }
        return false;
    }
    stack->undo();
    return true;
}

bool KdenliveTimelineBridge::nativeRedo(QString *errorOut)
{
    if (!Core::self() || !Core::self()->projectManager() || !Core::self()->projectManager()->current()) {
        if (errorOut != nullptr) {
            *errorOut = QStringLiteral("Kdenlive project document is not initialized");
        }
        return false;
    }
    const std::shared_ptr<DocUndoStack> stack = Core::self()->undoStack();
    if (!stack || !stack->canRedo()) {
        if (errorOut != nullptr) {
            *errorOut = QStringLiteral("Kdenlive DocUndoStack has no command to redo");
        }
        return false;
    }
    stack->redo();
    return true;
}

TimelineOperationResult KdenliveTimelineBridge::executeOperation(const TimelineOperation &agentOp, const QString &sequenceId)
{
    int projNum = 25;
    int projDen = 1;
    projectRate(&projNum, &projDen);
    const TimelineOperation op = toProjectTimebase(agentOp, projNum, projDen);
    TimelineOperationResult res;
    res.opId = op.opId;
    if (!m_inTransaction) {
        res.message = QStringLiteral("Cannot execute Kdenlive operation outside an active transaction");
        return res;
    }

    if (op.type == QStringLiteral("import_media")) {
        return handleImportMedia(op);
    }
    if (op.type == QStringLiteral("create_sequence")) {
        return handleCreateSequence(op, sequenceId);
    }
    if (op.type == QStringLiteral("export_sequence")) {
        return handleExportSequence(op, sequenceId);
    }

    const std::shared_ptr<TimelineItemModel> timeline = resolveTimeline(sequenceId);
    if (!timeline) {
        res.message = QStringLiteral("No active Kdenlive TimelineItemModel for sequence '%1'").arg(sequenceId);
        return res;
    }

    if (op.type == QStringLiteral("create_track")) {
        return handleCreateTrack(timeline, op);
    }
    if (op.type == QStringLiteral("place_clip")) {
        return handlePlaceClip(timeline, op);
    }
    if (op.type == QStringLiteral("move_clip")) {
        return handleMoveClip(timeline, op);
    }
    if (op.type == QStringLiteral("trim_clip")) {
        return handleTrimClip(timeline, op);
    }
    if (op.type == QStringLiteral("split_clip")) {
        return handleSplitClip(timeline, op);
    }
    if (op.type == QStringLiteral("delete_clip")) {
        return handleDeleteClip(timeline, op);
    }
    if (op.type == QStringLiteral("sync_clips")) {
        return handleSyncClips(timeline, op);
    }
    if (op.type == QStringLiteral("select_camera")) {
        return handleSelectCamera(timeline, op);
    }
    if (op.type == QStringLiteral("add_effect")) {
        return handleAddEffect(timeline, op, false);
    }
    if (op.type == QStringLiteral("add_audio_filter")) {
        return handleAddEffect(timeline, op, true);
    }
    if (op.type == QStringLiteral("set_effect_param")) {
        return handleSetEffectParam(timeline, op);
    }
    if (op.type == QStringLiteral("set_keyframe")) {
        return handleSetKeyframe(timeline, op);
    }
    if (op.type == QStringLiteral("set_audio_level")) {
        return handleSetAudioLevel(timeline, op);
    }
    if (op.type == QStringLiteral("add_caption")) {
        return handleAddCaption(timeline, op);
    }
    if (op.type == QStringLiteral("update_caption")) {
        return handleUpdateCaption(timeline, op);
    }
    if (op.type == QStringLiteral("delete_caption")) {
        return handleDeleteCaption(timeline, op);
    }
    if (op.type == QStringLiteral("add_lower_third")) {
        return handleAddLowerThird(timeline, op);
    }
    if (op.type == QStringLiteral("apply_mask")) {
        return handleApplyMask(timeline, op);
    }
    if (op.type == QStringLiteral("add_transition")) {
        return handleAddTransition(timeline, op);
    }
    if (op.type == QStringLiteral("set_clip_speed")) {
        return handleSetClipSpeed(timeline, op);
    }
    if (op.type == QStringLiteral("add_marker")) {
        return handleAddMarker(timeline, op);
    }

    res.message = QStringLiteral("Unsupported operation '%1' in KdenliveTimelineBridge").arg(op.type);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleImportMedia(const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    const QString sourcePath = firstNonEmptyString(op.params, {QStringLiteral("path"), QStringLiteral("uri"), QStringLiteral("source_path")});
    if (sourcePath.isEmpty()) {
        res.message = QStringLiteral("import_media requires params.path or params.uri for Kdenlive bin ingestion");
        return res;
    }

    const QFileInfo fi(sourcePath);
    if (!fi.exists()) {
        res.message = QStringLiteral("Source media file does not exist: '%1'").arg(sourcePath);
        return res;
    }
    const QString canonicalPath = fi.canonicalFilePath();

    const std::shared_ptr<ProjectItemModel> binModel = Core::self()->projectItemModel();
    if (!binModel || !binModel->getRootFolder()) {
        res.message = QStringLiteral("Kdenlive ProjectItemModel is not initialized");
        return res;
    }

    // Deduplicate against existing bin clips by canonical path to prevent duplicate media storage
    for (const QString &existingId : binModel->getAllClipIds()) {
        if (auto existingClip = binModel->getClipByBinID(existingId)) {
            const QString existingCanonical = QFileInfo(existingClip->clipUrl()).canonicalFilePath();
            if (!existingCanonical.isEmpty() && existingCanonical == canonicalPath) {
                if (!op.mediaRef.trimmed().isEmpty()) {
                    m_mediaAliases.insert(op.mediaRef.trimmed(), existingId);
                }
                res.applied = true;
                res.createdId = existingId;
                res.message = QStringLiteral("Reused existing Kdenlive Bin clip id '%1'").arg(existingId);
                return res;
            }
        }
    }

    const QString parentFolder = op.params.value(QStringLiteral("folder_id")).toString(binModel->getRootFolder()->clipId());
    const QString createdBinId = ClipCreator::createClipFromFile(sourcePath, parentFolder, binModel, m_txUndo, m_txRedo);
    if (createdBinId.isEmpty() || createdBinId == QStringLiteral("-1")) {
        res.message = QStringLiteral("Kdenlive ClipCreator failed to import '%1'").arg(sourcePath);
        return res;
    }

    if (!op.mediaRef.trimmed().isEmpty()) {
        m_mediaAliases.insert(op.mediaRef.trimmed(), createdBinId);
    }

    res.applied = true;
    res.createdId = createdBinId;
    res.message = QStringLiteral("Imported media into Kdenlive Bin as id '%1'").arg(createdBinId);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleCreateSequence(const TimelineOperation &op, const QString &sequenceId)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    if (m_adoptCurrentSequence) {
        // the current sequence is empty (prepareBatch): the cut goes into it, in the format prepareBatch set,
        // instead of a second, empty sequence the editor would be shown
        res.applied = true;
        res.createdId = sequenceId;
        res.message = QStringLiteral("Using the empty current sequence for the cut");
        res.metadata.insert(QStringLiteral("adopted_current_sequence"), true);
        return res;
    }

    const std::shared_ptr<ProjectItemModel> binModel = Core::self()->projectItemModel();
    if (!binModel || !binModel->getRootFolder()) {
        res.message = QStringLiteral("Kdenlive ProjectItemModel is not initialized");
        return res;
    }

    const QString seqName = op.params.value(QStringLiteral("name")).toString(QStringLiteral("AI Sequence"));
    const int videoTracks = qMax(1, op.params.value(QStringLiteral("video_tracks")).toInt(2));
    const int audioTracks = qMax(1, op.params.value(QStringLiteral("audio_tracks")).toInt(2));
    const QString parentFolder = binModel->getRootFolder()->clipId();

    // ClipCreator takes {audio, video} (V1.5 passed them swapped, harmless only while both counts were equal).
    const QString binSeqId = ClipCreator::createPlaylistClipWithUndo(seqName, {audioTracks, videoTracks}, parentFolder, binModel, m_txUndo, m_txRedo);
    if (binSeqId.isEmpty() || binSeqId == QStringLiteral("-1")) {
        res.message = QStringLiteral("Failed to create Kdenlive sequence '%1'").arg(seqName);
        return res;
    }

    res.applied = true;
    res.createdId = binSeqId;
    res.message = QStringLiteral("Created Kdenlive sequence '%1' (bin id '%2')").arg(seqName, binSeqId);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleCreateTrack(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    const QString kind = firstNonEmptyString(op.params, {QStringLiteral("kind"), QStringLiteral("track_type")}).toLower();
    const bool isAudio = (kind == QStringLiteral("audio"));
    const QString trackName = op.params.value(QStringLiteral("name")).toString(op.trackId);
    const int position = op.params.value(QStringLiteral("position")).toInt(-1);

    if (m_adoptCurrentSequence && !op.trackId.trimmed().isEmpty()) {
        const int existing = existingLogicalTrack(timeline, op.trackId);
        if (existing >= 0 && timeline->isAudioTrack(existing) == isAudio && timeline->getTrackClipsCount(existing) == 0) {
            m_trackAliases.insert(op.trackId.trimmed(), existing);
            res.applied = true;
            res.createdId = QString::number(existing);
            res.message = QStringLiteral("Using the existing empty %1 track %2").arg(isAudio ? QStringLiteral("audio") : QStringLiteral("video"), op.trackId.trimmed());
            return res;
        }
    }

    int createdTrackId = -1;
    if (!timeline->requestTrackInsertion(position, createdTrackId, trackName, isAudio, m_txUndo, m_txRedo)) {
        res.message = QStringLiteral("TimelineItemModel::requestTrackInsertion failed for track '%1'").arg(trackName);
        return res;
    }

    if (!op.trackId.trimmed().isEmpty()) {
        m_trackAliases.insert(op.trackId.trimmed(), createdTrackId);
    }

    res.applied = true;
    res.createdId = QString::number(createdTrackId);
    res.message = QStringLiteral("Inserted Kdenlive %1 track id %2").arg(isAudio ? QStringLiteral("audio") : QStringLiteral("video")).arg(createdTrackId);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handlePlaceClip(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    if (op.params.value(QStringLiteral("clip_kind")).toString() == QStringLiteral("kdenlivetitle")) {
        return handleAddLowerThird(timeline, op);
    }

    int trackId = -1;
    if (!resolveTrackId(timeline, op.trackId, &trackId)) {
        res.message = QStringLiteral("Unknown Kdenlive track_id '%1'").arg(op.trackId);
        return res;
    }

    const QString binId = resolveBinId(op.mediaRef);
    if (binId.isEmpty()) {
        res.message = QStringLiteral("place_clip requires non-empty media_ref");
        return res;
    }

    // Ensure newly imported bin clips have finished loading their producer before insertion.
    const std::shared_ptr<ProjectItemModel> binModel = Core::self() ? Core::self()->projectItemModel() : nullptr;
    std::shared_ptr<ProjectClip> binClip = binModel ? binModel->getClipByBinID(binId) : nullptr;
    if (binClip && !binClip->statusReady()) {
        QElapsedTimer waited;
        waited.start();
        while (binClip && !binClip->statusReady() && waited.elapsed() < 15000) {
            QCoreApplication::processEvents(QEventLoop::ExcludeUserInputEvents, 50);
            QThread::msleep(5);
        }
    }

    // Kdenlive inserts an audio+video clip on a video track as a grouped A/V pair unless the bin id carries its
    // stream prefix. The agents place picture (V1) and dialogue (A1) separately, so honour "stream": an untrimmed
    // audio twin would otherwise occupy the audio track and block the next shot. Passing /in/out (inclusive) trims
    // the clip before track placement so consecutive or out-of-order shots never collide or drift by a frame.
    const QString stream = op.params.value(QStringLiteral("stream")).toString();
    QString insertId =
        stream == QLatin1String("video") ? QStringLiteral("V") + binId : (stream == QLatin1String("audio") ? QStringLiteral("A") + binId : binId);
    bool trimmedAtCreation = false;
    if (op.frameRange.outFrame >= op.frameRange.inFrame && op.frameRange.inFrame >= 0 && binClip) {
        const int maxOut = qMax(0, static_cast<int>(binClip->frameDuration()) - 1);
        const int safeIn = qBound(0, op.frameRange.inFrame, maxOut);
        const int safeOut = qBound(safeIn, op.frameRange.outFrame, maxOut);
        if (safeIn > 0 || safeOut < maxOut) {
            insertId += QStringLiteral("/%1/%2").arg(safeIn).arg(safeOut);
            trimmedAtCreation = true;
        }
    }

    int createdClipId = -1;
    if (!timeline->requestClipInsertion(insertId, trackId, op.frameRange.timelineStart, createdClipId, false, true, false, m_txUndo, m_txRedo)) {
        QStringList layout;
        for (int tid : timeline->getAllTracksIds()) {
            layout << QStringLiteral("%1:%2@%3[%4 items]")
                          .arg(tid)
                          .arg(timeline->isAudioTrack(tid) ? QStringLiteral("A") : QStringLiteral("V"))
                          .arg(timeline->getTrackPosition(tid))
                          .arg(timeline->getItemsInRange(tid, 0, -1, false).size());
        }
        res.message = QStringLiteral("TimelineItemModel::requestClipInsertion failed for %1 on track %2 at frame %3 (tracks %4)")
                          .arg(insertId)
                          .arg(trackId)
                          .arg(op.frameRange.timelineStart)
                          .arg(layout.join(QLatin1Char(' ')));
        return res;
    }

    if (!trimmedAtCreation) {
        const int initialPlaytime = timeline->getClipPlaytime(createdClipId);
        if (op.frameRange.inFrame > 0 && initialPlaytime > op.frameRange.inFrame) {
            int leftTrimmedSize = initialPlaytime - op.frameRange.inFrame;
            if (timeline->requestItemResize(createdClipId, leftTrimmedSize, false, false, m_txUndo, m_txRedo)) {
                timeline->requestClipMove(createdClipId, trackId, op.frameRange.timelineStart, true, true, false, true, m_txUndo, m_txRedo);
            }
        }

        if (op.frameRange.outFrame >= op.frameRange.inFrame) {
            int requestedDuration = op.frameRange.outFrame - op.frameRange.inFrame + 1;
            if (requestedDuration > 0 && requestedDuration != timeline->getClipPlaytime(createdClipId)) {
                if (!timeline->requestItemResize(createdClipId, requestedDuration, true, false, m_txUndo, m_txRedo)) {
                    res.message = QStringLiteral("Inserted clip %1 but failed to resize to duration %2").arg(createdClipId).arg(requestedDuration);
                    return res;
                }
            }
        }
    }

    if (!op.clipId.trimmed().isEmpty()) {
        m_clipAliases.insert(op.clipId.trimmed(), createdClipId);
    }

    res.applied = true;
    res.createdId = QString::number(createdClipId);
    res.message = QStringLiteral("Inserted clip %1 on track %2 at frame %3").arg(createdClipId).arg(trackId).arg(op.frameRange.timelineStart);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleMoveClip(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    int clipId = -1;
    if (!resolveClipId(timeline, op.clipId, &clipId)) {
        res.message = QStringLiteral("Unknown Kdenlive clip_id '%1'").arg(op.clipId);
        return res;
    }

    int targetTrackId = timeline->getClipTrackId(clipId);
    if (!op.trackId.trimmed().isEmpty() && !resolveTrackId(timeline, op.trackId, &targetTrackId)) {
        res.message = QStringLiteral("Unknown target track_id '%1'").arg(op.trackId);
        return res;
    }

    const int targetPos =
        op.params.contains(QStringLiteral("timeline_start")) ? op.params.value(QStringLiteral("timeline_start")).toInt(0) : op.frameRange.timelineStart;
    if (!timeline->requestClipMove(clipId, targetTrackId, targetPos, true, true, false, true, m_txUndo, m_txRedo)) {
        res.message = QStringLiteral("TimelineItemModel::requestClipMove failed for clip %1").arg(clipId);
        return res;
    }

    res.applied = true;
    res.createdId = QString::number(clipId);
    res.message = QStringLiteral("Moved clip %1 to track %2 frame %3").arg(clipId).arg(targetTrackId).arg(targetPos);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleTrimClip(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    int clipId = -1;
    if (!resolveClipId(timeline, op.clipId, &clipId)) {
        res.message = QStringLiteral("Unknown Kdenlive clip_id '%1'").arg(op.clipId);
        return res;
    }

    int targetDuration = op.frameRange.outFrame - op.frameRange.inFrame;
    if (targetDuration <= 0) {
        targetDuration = op.params.value(QStringLiteral("duration_frames")).toInt(0);
    }
    if (targetDuration <= 0) {
        res.message = QStringLiteral("trim_clip requires positive duration");
        return res;
    }

    const bool trimRight = op.params.value(QStringLiteral("right")).toBool(true);
    if (!timeline->requestItemResize(clipId, targetDuration, trimRight, false, m_txUndo, m_txRedo)) {
        res.message = QStringLiteral("TimelineItemModel::requestItemResize failed for clip %1").arg(clipId);
        return res;
    }

    res.applied = true;
    res.createdId = QString::number(clipId);
    res.message = QStringLiteral("Resized clip %1 to %2 frames").arg(clipId).arg(targetDuration);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleSplitClip(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    int clipId = -1;
    if (!resolveClipId(timeline, op.clipId, &clipId)) {
        res.message = QStringLiteral("Unknown Kdenlive clip_id '%1'").arg(op.clipId);
        return res;
    }

    int splitFrame = op.frameRange.timelineStart;
    if (op.params.contains(QStringLiteral("split_frame"))) {
        splitFrame = op.params.value(QStringLiteral("split_frame")).toInt(-1);
    } else if (op.params.contains(QStringLiteral("position"))) {
        splitFrame = op.params.value(QStringLiteral("position")).toInt(-1);
    }

    int newClipId = -1;
    if (!TimelineFunctions::processClipCut(timeline, clipId, splitFrame, newClipId, m_txUndo, m_txRedo)) {
        res.message = QStringLiteral("TimelineFunctions::processClipCut failed for clip %1 at frame %2").arg(clipId).arg(splitFrame);
        return res;
    }

    const QString alias = op.params.value(QStringLiteral("new_clip_id")).toString().trimmed();
    if (!alias.isEmpty()) {
        m_clipAliases.insert(alias, newClipId);
    }

    res.applied = true;
    res.createdId = QString::number(newClipId);
    res.message = QStringLiteral("Split clip %1 at frame %2; right clip id is %3").arg(clipId).arg(splitFrame).arg(newClipId);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleDeleteClip(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    int clipId = -1;
    if (!resolveClipId(timeline, op.clipId, &clipId)) {
        res.message = QStringLiteral("Unknown Kdenlive clip_id '%1'").arg(op.clipId);
        return res;
    }

    if (!timeline->requestItemDeletion(clipId, m_txUndo, m_txRedo, false)) {
        res.message = QStringLiteral("TimelineItemModel::requestItemDeletion failed for clip %1").arg(clipId);
        return res;
    }

    res.applied = true;
    res.message = QStringLiteral("Deleted clip %1").arg(clipId);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleSyncClips(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    const QJsonArray clipIds = op.params.value(QStringLiteral("clip_ids")).toArray();
    if (clipIds.size() < 2) {
        res.message = QStringLiteral("sync_clips requires at least 2 clip_ids");
        return res;
    }

    int refCid = -1;
    const QString refKey = op.params.value(QStringLiteral("reference_clip_id")).toString(clipIds.first().toString());
    if (!resolveClipId(timeline, refKey, &refCid)) {
        res.message = QStringLiteral("Unknown reference clip '%1'").arg(refKey);
        return res;
    }
    const int refPos = timeline->getClipPosition(refCid);
    const QJsonObject offsets = op.params.value(QStringLiteral("offsets")).toObject();

    for (const QJsonValue &v : clipIds) {
        const QString key = v.toString();
        int cid = -1;
        if (!resolveClipId(timeline, key, &cid)) {
            res.message = QStringLiteral("Unknown clip '%1' in sync_clips").arg(key);
            return res;
        }
        const int targetPos = qMax(0, refPos + offsets.value(key).toInt(0));
        const int tid = timeline->getClipTrackId(cid);
        if (!timeline->requestClipMove(cid, tid, targetPos, true, true, false, true, m_txUndo, m_txRedo)) {
            res.message = QStringLiteral("Failed to align clip %1 during sync_clips").arg(cid);
            return res;
        }
    }

    res.applied = true;
    res.message = QStringLiteral("Synchronized %1 Kdenlive clips").arg(clipIds.size());
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleSelectCamera(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    const QString cameraId = firstNonEmptyString(op.params, {QStringLiteral("camera_id"), QStringLiteral("angle")});
    if (cameraId.isEmpty() && !op.params.contains(QStringLiteral("camera_index"))) {
        res.message = QStringLiteral("select_camera requires camera_id, angle, or camera_index");
        return res;
    }

    if (!op.clipId.trimmed().isEmpty()) {
        int clipId = -1;
        if (!resolveClipId(timeline, op.clipId, &clipId)) {
            res.message = QStringLiteral("Unknown Kdenlive clip_id '%1'").arg(op.clipId);
            return res;
        }
        const bool enableClip = op.params.value(QStringLiteral("active")).toBool(true);
        const PlaylistState::ClipState desiredState = enableClip ? PlaylistState::VideoOnly : PlaylistState::Disabled;
        if (!TimelineFunctions::changeClipState(timeline, clipId, desiredState, m_txUndo, m_txRedo)) {
            res.message = QStringLiteral("Failed to toggle camera clip state for clip %1").arg(clipId);
            return res;
        }
    }

    res.applied = true;
    res.createdId = cameraId.isEmpty() ? QStringLiteral("cam-%1").arg(op.params.value(QStringLiteral("camera_index")).toInt(0)) : cameraId;
    res.message = QStringLiteral("Applied multicam camera selection '%1'").arg(res.createdId);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleAddEffect(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op,
                                                                bool asAudioFilter)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    // The agents send an MLT service plus their own label (filter_id "flt_a1_highpass"). Use the first candidate that
    // Kdenlive's effect repository knows: an unknown id makes Kdenlive throw (V1.5 aborted the whole app here).
    const QStringList idKeys =
        asAudioFilter ? QStringList{QStringLiteral("mlt_service"), QStringLiteral("effect_id"), QStringLiteral("filter"), QStringLiteral("filter_id")}
                      : QStringList{QStringLiteral("mlt_service"), QStringLiteral("effect_id"), QStringLiteral("effect")};
    QString effectId;
    QStringList tried;
    for (const QString &key : idKeys) {
        const QString candidate = op.params.value(key).toString().trimmed();
        if (candidate.isEmpty()) {
            continue;
        }
        tried << candidate;
        if (EffectsRepository::get()->exists(candidate)) {
            effectId = candidate;
            break;
        }
    }
    if (effectId.isEmpty()) {
        res.message = tried.isEmpty() ? QStringLiteral("Missing effect_id / filter_id parameter")
                                      : QStringLiteral("No installed Kdenlive effect matches %1").arg(tried.join(QStringLiteral(", ")));
        return res;
    }

    std::shared_ptr<EffectStackModel> stack;
    if (!op.clipId.trimmed().isEmpty()) {
        int clipId = -1;
        if (!resolveClipId(timeline, op.clipId, &clipId)) {
            res.message = QStringLiteral("Unknown clip_id '%1'").arg(op.clipId);
            return res;
        }
        stack = timeline->getClipEffectStack(clipId);
    } else if (!op.trackId.trimmed().isEmpty()) {
        int trackId = -1;
        if (!resolveTrackId(timeline, op.trackId, &trackId)) {
            res.message = QStringLiteral("Unknown track_id '%1'").arg(op.trackId);
            return res;
        }
        stack = timeline->getTrackEffectStackModel(trackId);
    } else {
        stack = timeline->getMasterEffectStackModel();
    }

    if (!stack) {
        res.message = QStringLiteral("Target EffectStackModel is unavailable");
        return res;
    }

    if (!stack->appendEffectWithUndo(effectId, m_txUndo, m_txRedo)) {
        res.message = QStringLiteral("EffectStackModel::appendEffectWithUndo failed for '%1'").arg(effectId);
        return res;
    }

    QJsonObject initialParams = op.params.value(QStringLiteral("parameters")).toObject();
    if (initialParams.isEmpty()) {
        initialParams = op.params.value(QStringLiteral("mlt_params")).toObject(); // the department's parameter key
    }
    if (!initialParams.isEmpty()) {
        // Always configure the newly appended effect (last row) rather than the first matching effectId,
        // otherwise a second instance of the same service (e.g. two avfilter.compand filters) overwrites
        // the first instance and leaves the second at Kdenlive's built-in defaults.
        std::shared_ptr<AssetParameterModel> assetModel;
        const int rowCount = stack->rowCount();
        if (rowCount > 0) {
            assetModel = std::dynamic_pointer_cast<AssetParameterModel>(stack->getEffectStackRow(rowCount - 1));
        }
        if (!assetModel) {
            assetModel = stack->getAssetModelById(effectId);
        }
        if (assetModel) {
            const ProfileModel *projProfile =
                (Core::self() && Core::self()->getCurrentProfile()) ? Core::self()->getCurrentProfile().get() : nullptr;
            const int projW = projProfile ? projProfile->width() : 0;
            const int projH = projProfile ? projProfile->height() : 0;
            const double projFps = (projProfile && projProfile->frame_rate_den() > 0)
                                       ? double(projProfile->frame_rate_num()) / double(projProfile->frame_rate_den())
                                       : 0.0;
            const double batchFps = (m_batchFpsNum > 0 && m_batchFpsDen > 0) ? double(m_batchFpsNum) / double(m_batchFpsDen) : 0.0;

            auto rescaleQtBlendRect = [&](const QString &rectVal) -> QString {
                if (m_batchWidth <= 0 || m_batchHeight <= 0 || projW <= 0 || projH <= 0) {
                    return rectVal;
                }
                const bool scaleGeom = (m_batchWidth != projW || m_batchHeight != projH);
                const bool scaleTime = (batchFps > 0.0 && projFps > 0.0 && std::abs(batchFps - projFps) > 1e-3);
                if (!scaleGeom && !scaleTime) {
                    return rectVal;
                }
                const double sx = double(projW) / double(m_batchWidth);
                const double sy = double(projH) / double(m_batchHeight);
                const double sf = scaleTime ? (projFps / batchFps) : 1.0;
                const QStringList segs = rectVal.split(QLatin1Char(';'), Qt::SkipEmptyParts);
                QStringList outSegs;
                outSegs.reserve(segs.size());
                for (const QString &seg : segs) {
                    const int eq = seg.indexOf(QLatin1Char('='));
                    QString prefix;
                    QString body = seg.trimmed();
                    if (eq > 0) {
                        bool okF = false;
                        const int fNum = seg.left(eq).trimmed().toInt(&okF);
                        prefix = okF ? QString::number(int(std::llround(double(fNum) * sf))) + QLatin1Char('=') : seg.left(eq + 1);
                        body = seg.mid(eq + 1).trimmed();
                    }
                    const QStringList parts = body.split(QRegularExpression(QStringLiteral("\\s+")), Qt::SkipEmptyParts);
                    if (parts.size() >= 4 && !parts.at(0).endsWith(QLatin1Char('%'))) {
                        bool ok0 = false, ok1 = false, ok2 = false, ok3 = false;
                        const double x = parts.at(0).toDouble(&ok0);
                        const double y = parts.at(1).toDouble(&ok1);
                        const double w = parts.at(2).toDouble(&ok2);
                        const double h = parts.at(3).toDouble(&ok3);
                        if (ok0 && ok1 && ok2 && ok3) {
                            QStringList rebuilt;
                            rebuilt << QString::number(int(std::llround(x * sx)))
                                    << QString::number(int(std::llround(y * sy)))
                                    << QString::number(qMax(1, int(std::llround(w * sx))))
                                    << QString::number(qMax(1, int(std::llround(h * sy))));
                            for (int pi = 4; pi < parts.size(); ++pi) {
                                rebuilt << parts.at(pi);
                            }
                            outSegs << (prefix + rebuilt.join(QLatin1Char(' ')));
                            continue;
                        }
                    }
                    outSegs << seg;
                }
                return outSegs.join(QLatin1Char(';'));
            };

            for (auto it = initialParams.constBegin(); it != initialParams.constEnd(); ++it) {
                QString paramKey = it.key();
                QString paramVal = jsonValueToParamString(it.value());
                if (effectId == QLatin1String("avfilter.highpass") || effectId == QLatin1String("avfilter.lowpass")) {
                    if (paramKey == QLatin1String("av.frequency") || paramKey == QLatin1String("av.f")) {
                        assetModel->setParameter(QStringLiteral("av.f"), paramVal, true);
                        assetModel->setParameter(QStringLiteral("av.frequency"), paramVal, true);
                        continue;
                    }
                }
                if (effectId == QLatin1String("qtblend") && paramKey == QLatin1String("rect")) {
                    paramVal = rescaleQtBlendRect(paramVal);
                }
                assetModel->setParameter(paramKey, paramVal, true);
            }
        }
    }

    res.applied = true;
    res.createdId = effectId;
    res.message = QStringLiteral("Appended effect '%1' to Kdenlive EffectStackModel").arg(effectId);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleSetEffectParam(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    const QString effectId = firstNonEmptyString(op.params, {QStringLiteral("effect_id"), QStringLiteral("effect_instance_id"), QStringLiteral("filter_id")});
    const QString paramName = firstNonEmptyString(op.params, {QStringLiteral("param_name"), QStringLiteral("parameter")});
    if (effectId.isEmpty() || paramName.isEmpty() || !op.params.contains(QStringLiteral("value"))) {
        res.message = QStringLiteral("set_effect_param requires effect_id, param_name, and value");
        return res;
    }

    std::shared_ptr<EffectStackModel> stack;
    if (!op.clipId.trimmed().isEmpty()) {
        int clipId = -1;
        if (!resolveClipId(timeline, op.clipId, &clipId)) {
            res.message = QStringLiteral("Unknown clip_id '%1'").arg(op.clipId);
            return res;
        }
        stack = timeline->getClipEffectStack(clipId);
    } else if (!op.trackId.trimmed().isEmpty()) {
        int trackId = -1;
        if (!resolveTrackId(timeline, op.trackId, &trackId)) {
            res.message = QStringLiteral("Unknown track_id '%1'").arg(op.trackId);
            return res;
        }
        stack = timeline->getTrackEffectStackModel(trackId);
    } else {
        stack = timeline->getMasterEffectStackModel();
    }

    if (!stack) {
        res.message = QStringLiteral("Target EffectStackModel is unavailable");
        return res;
    }
    const std::shared_ptr<AssetParameterModel> assetModel = stack->getAssetModelById(effectId);
    if (!assetModel) {
        res.message = QStringLiteral("Effect '%1' not found on target EffectStackModel").arg(effectId);
        return res;
    }

    const QString prevVal = assetModel->getParamFromName(paramName).toString();
    const QString nextVal = jsonValueToParamString(op.params.value(QStringLiteral("value")));
    assetModel->setParameter(paramName, nextVal, true);

    std::weak_ptr<AssetParameterModel> weakAsset = assetModel;
    Fun localUndo = [weakAsset, paramName, prevVal]() {
        if (auto locked = weakAsset.lock()) {
            locked->setParameter(paramName, prevVal, true);
            return true;
        }
        return false;
    };
    Fun localRedo = [weakAsset, paramName, nextVal]() {
        if (auto locked = weakAsset.lock()) {
            locked->setParameter(paramName, nextVal, true);
            return true;
        }
        return false;
    };
    composeUndoRedo(std::move(localUndo), std::move(localRedo));

    res.applied = true;
    res.createdId = effectId;
    res.message = QStringLiteral("Updated effect '%1' parameter '%2'").arg(effectId, paramName);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleSetKeyframe(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    int clipId = -1;
    if (!resolveClipId(timeline, op.clipId, &clipId)) {
        res.message = QStringLiteral("set_keyframe requires valid clip_id on Kdenlive backend");
        return res;
    }

    const std::shared_ptr<EffectStackModel> stack = timeline->getClipEffectStack(clipId);
    if (!stack) {
        res.message = QStringLiteral("Clip %1 has no EffectStackModel").arg(clipId);
        return res;
    }

    const int frame = op.params.contains(QStringLiteral("frame")) ? op.params.value(QStringLiteral("frame")).toInt(0) : op.frameRange.inFrame;
    const double val = op.params.value(QStringLiteral("value")).toDouble(0.0);
    if (!stack->addEffectKeyFrame(frame, val)) {
        res.message = QStringLiteral("EffectStackModel::addEffectKeyFrame failed at frame %1").arg(frame);
        return res;
    }

    std::weak_ptr<EffectStackModel> weakStack = stack;
    Fun localUndo = [weakStack, frame]() {
        if (auto locked = weakStack.lock()) {
            return locked->removeKeyFrame(frame);
        }
        return false;
    };
    Fun localRedo = [weakStack, frame, val]() {
        if (auto locked = weakStack.lock()) {
            return locked->addEffectKeyFrame(frame, val);
        }
        return false;
    };
    composeUndoRedo(std::move(localUndo), std::move(localRedo));

    res.applied = true;
    res.createdId = QString::number(clipId);
    res.message = QStringLiteral("Added keyframe on clip %1 at frame %2").arg(clipId).arg(frame);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleSetAudioLevel(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    std::shared_ptr<EffectStackModel> stack;
    if (!op.clipId.trimmed().isEmpty()) {
        int clipId = -1;
        if (!resolveClipId(timeline, op.clipId, &clipId)) {
            res.message = QStringLiteral("Unknown clip_id '%1'").arg(op.clipId);
            return res;
        }
        stack = timeline->getClipEffectStack(clipId);
    } else if (!op.trackId.trimmed().isEmpty()) {
        int trackId = -1;
        if (!resolveTrackId(timeline, op.trackId, &trackId)) {
            res.message = QStringLiteral("Unknown track_id '%1'").arg(op.trackId);
            return res;
        }
        stack = timeline->getTrackEffectStackModel(trackId);
    } else {
        stack = timeline->getMasterEffectStackModel();
    }

    if (!stack) {
        res.message = QStringLiteral("Target EffectStackModel unavailable for set_audio_level");
        return res;
    }

    const QString volumeFilterId = QStringLiteral("volume");
    if (!stack->hasFilter(volumeFilterId)) {
        if (!stack->appendEffectWithUndo(volumeFilterId, m_txUndo, m_txRedo)) {
            res.message = QStringLiteral("Failed to append MLT volume filter for set_audio_level");
            return res;
        }
    }

    const double gainDb = op.params.value(QStringLiteral("gain_db")).toDouble(op.params.value(QStringLiteral("level_db")).toDouble(0.0));
    if (auto assetModel = stack->getAssetModelById(volumeFilterId)) {
        const QString prevVal = assetModel->getParamFromName(QStringLiteral("level")).toString();
        const QString nextVal = QString::number(gainDb, 'f', 2);
        assetModel->setParameter(QStringLiteral("level"), nextVal, true);

        std::weak_ptr<AssetParameterModel> weakAsset = assetModel;
        Fun localUndo = [weakAsset, prevVal]() {
            if (auto locked = weakAsset.lock()) {
                locked->setParameter(QStringLiteral("level"), prevVal, true);
                return true;
            }
            return false;
        };
        Fun localRedo = [weakAsset, nextVal]() {
            if (auto locked = weakAsset.lock()) {
                locked->setParameter(QStringLiteral("level"), nextVal, true);
                return true;
            }
            return false;
        };
        composeUndoRedo(std::move(localUndo), std::move(localRedo));
    }

    res.applied = true;
    res.message = QStringLiteral("Set MLT volume level to %1 dB").arg(gainDb, 0, 'f', 2);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleAddCaption(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    const QString text = op.params.value(QStringLiteral("text")).toString().trimmed();
    if (text.isEmpty()) {
        res.message = QStringLiteral("add_caption requires non-empty params.text");
        return res;
    }

    std::shared_ptr<SubtitleModel> subModel = timeline->getSubtitleModel();
    if (!subModel) {
        subModel = timeline->createSubtitleModel();
    }
    if (!subModel) {
        res.message = QStringLiteral("Failed to obtain Kdenlive SubtitleModel");
        return res;
    }

    // Apply crisp broadcast/YouTube ASS styling to Kdenlive's subtitle filter once per track (undo-safe),
    // replacing libass's tiny unstyled default font. (libass treats .srt PlayResY as 288, so FontSize=17
    // renders at ~6% of frame height cleanly across both 1080p and 4K.)
    if (subModel->getStyle().trimmed().isEmpty()) {
        const QJsonObject styleObj = op.params.value(QStringLiteral("caption_style")).toObject();
        QString fontName = styleObj.value(QStringLiteral("font_family")).toString(QStringLiteral("Helvetica Neue"));
        if (fontName == QLatin1String("DejaVu Sans")) {
            fontName = QStringLiteral("Helvetica Neue");
        }
        const QString alignStr = styleObj.value(QStringLiteral("alignment")).toString(QStringLiteral("bottom_center"));
        const int alignCode = (alignStr == QLatin1String("top_center")) ? 8 : (alignStr == QLatin1String("middle_center") ? 5 : 2);
        const QString forceStyle = QStringLiteral(
                                       "FontName=%1,FontSize=20,Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00121212,"
                                       "BackColour=&HA0000000,BorderStyle=1,Outline=2.4,Shadow=1.2,Alignment=%2,MarginV=28")
                                       .arg(fontName)
                                       .arg(alignCode);
        subModel->setStyle(forceStyle, m_txUndo, m_txRedo);
    }

    const double fps = Core::self()->getCurrentFps() > 0.0 ? Core::self()->getCurrentFps() : 25.0;
    const int startFrame = op.frameRange.timelineStart;
    const int duration = op.frameRange.outFrame > op.frameRange.inFrame ? (op.frameRange.outFrame - op.frameRange.inFrame)
                                                                        : op.params.value(QStringLiteral("duration_frames")).toInt(50);
    const GenTime startTime(startFrame, fps);
    const GenTime endTime(startFrame + qMax(1, duration), fps);

    if (!subModel->addSubtitle(startTime, endTime, text, m_txUndo, m_txRedo)) {
        res.message = QStringLiteral("SubtitleModel::addSubtitle failed");
        return res;
    }

    res.applied = true;
    res.createdId = QString::number(subModel->getIdForStartPos(startTime));
    res.message = QStringLiteral("Added subtitle caption at frame %1").arg(startFrame);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleUpdateCaption(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    std::shared_ptr<SubtitleModel> subModel = timeline->getSubtitleModel();
    if (!subModel) {
        res.message = QStringLiteral("Timeline has no active SubtitleModel");
        return res;
    }

    const QString newText = op.params.value(QStringLiteral("text")).toString().trimmed();
    if (newText.isEmpty()) {
        res.message = QStringLiteral("update_caption requires non-empty params.text");
        return res;
    }

    int subId = op.params.value(QStringLiteral("caption_id")).toString().toInt();
    if (subId <= 0) {
        const double fps = Core::self()->getCurrentFps() > 0.0 ? Core::self()->getCurrentFps() : 25.0;
        subId = subModel->getIdForStartPos(GenTime(op.frameRange.timelineStart, fps));
    }
    if (subId <= 0) {
        res.message = QStringLiteral("Could not locate target subtitle caption for update_caption");
        return res;
    }

    const QString prevText = subModel->getText(subId);
    if (!subModel->editSubtitle(subId, newText)) {
        res.message = QStringLiteral("SubtitleModel::editSubtitle failed for subtitle %1").arg(subId);
        return res;
    }

    std::weak_ptr<SubtitleModel> weakSub = subModel;
    composeUndoRedo(
        [weakSub, subId, prevText]() {
            if (auto locked = weakSub.lock()) {
                return locked->editSubtitle(subId, prevText);
            }
            return false;
        },
        [weakSub, subId, newText]() {
            if (auto locked = weakSub.lock()) {
                return locked->editSubtitle(subId, newText);
            }
            return false;
        });

    res.applied = true;
    res.createdId = QString::number(subId);
    res.message = QStringLiteral("Updated subtitle caption %1").arg(subId);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleDeleteCaption(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    std::shared_ptr<SubtitleModel> subModel = timeline->getSubtitleModel();
    if (!subModel) {
        res.message = QStringLiteral("Timeline has no active SubtitleModel");
        return res;
    }

    const double fps = Core::self()->getCurrentFps() > 0.0 ? Core::self()->getCurrentFps() : 25.0;
    int subId = op.params.value(QStringLiteral("caption_id")).toString().toInt();
    if (subId <= 0) {
        subId = subModel->getIdForStartPos(GenTime(op.frameRange.timelineStart, fps));
    }
    if (subId <= 0) {
        res.message = QStringLiteral("Could not locate target subtitle caption for delete_caption");
        return res;
    }

    const QString prevText = subModel->getText(subId);
    const GenTime startTime(op.frameRange.timelineStart, fps);
    const int duration = qMax(1, op.frameRange.outFrame - op.frameRange.inFrame);
    const GenTime endTime(op.frameRange.timelineStart + duration, fps);

    if (!subModel->removeSubtitle(subId)) {
        res.message = QStringLiteral("SubtitleModel::removeSubtitle failed for subtitle %1").arg(subId);
        return res;
    }

    std::weak_ptr<SubtitleModel> weakSub = subModel;
    composeUndoRedo(
        [weakSub, subId, startTime, endTime, prevText]() {
            if (auto locked = weakSub.lock()) {
                return locked->addSubtitle(subId, startTime, endTime, prevText);
            }
            return false;
        },
        [weakSub, startTime]() {
            if (auto locked = weakSub.lock()) {
                const int id = locked->getIdForStartPos(startTime);
                return id > 0 ? locked->removeSubtitle(id) : true;
            }
            return false;
        });

    res.applied = true;
    res.createdId = QString::number(subId);
    res.message = QStringLiteral("Deleted subtitle caption %1").arg(subId);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleAddLowerThird(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    const std::shared_ptr<ProjectItemModel> binModel = Core::self()->projectItemModel();
    if (!binModel || !binModel->getRootFolder()) {
        res.message = QStringLiteral("Kdenlive ProjectItemModel is not initialized");
        return res;
    }

    int trackId = -1;
    const QString requestedTrack = op.trackId.trimmed().isEmpty() ? QStringLiteral("V2") : op.trackId;
    if (!resolveTrackId(timeline, requestedTrack, &trackId)) {
        res.message = QStringLiteral("Unknown target track '%1' for lower third").arg(requestedTrack);
        return res;
    }

    const QString speakerName = firstNonEmptyString(op.params, {QStringLiteral("speaker_name"), QStringLiteral("title"), QStringLiteral("name")});
    const QString subtitle = op.params.value(QStringLiteral("subtitle")).toString();
    const QString accentHex = op.params.value(QStringLiteral("accent_hex")).toString(QStringLiteral("#FF5A1F"));
    QString titleXml = op.params.value(QStringLiteral("kdenlive_title_xml")).toString();
    if (titleXml.isEmpty()) {
        const QString escSpeaker = speakerName.toHtmlEscaped();
        const QString escSub = subtitle.toHtmlEscaped();
        titleXml = QStringLiteral(
                       "<kdenlivetitle duration=\"125\" LC_NUMERIC=\"C\" width=\"1920\" height=\"1080\" out=\"124\">"
                       "<item type=\"QGraphicsRectItem\" z-index=\"0\">"
                       "<position x=\"100\" y=\"840\"><transform>1,0,0,0,1,0,0,0,1</transform></position>"
                       "<content brushcolor=\"20,23,29,220\" pencolor=\"0,0,0,0\" penwidth=\"0\" rect=\"0,0,620,120\"/>"
                       "</item>"
                       "<item type=\"QGraphicsRectItem\" z-index=\"1\">"
                       "<position x=\"100\" y=\"840\"><transform>1,0,0,0,1,0,0,0,1</transform></position>"
                       "<content brushcolor=\"%3\" pencolor=\"0,0,0,0\" penwidth=\"0\" rect=\"0,0,10,120\"/>"
                       "</item>"
                       "<item type=\"QGraphicsTextItem\" z-index=\"2\">"
                       "<position x=\"132\" y=\"856\"><transform>1,0,0,0,1,0,0,0,1</transform></position>"
                       "<content font=\"Sans\" font-size=\"40\" font-weight=\"700\" font-color=\"255,255,255,255\">%1</content>"
                       "</item>"
                       "<item type=\"QGraphicsTextItem\" z-index=\"3\">"
                       "<position x=\"132\" y=\"910\"><transform>1,0,0,0,1,0,0,0,1</transform></position>"
                       "<content font=\"Sans\" font-size=\"24\" font-weight=\"500\" font-color=\"200,208,220,255\">%2</content>"
                       "</item>"
                       "</kdenlivetitle>")
                       .arg(escSpeaker, escSub, accentHex);
    }

    const int duration = op.frameRange.outFrame > op.frameRange.inFrame
                             ? (op.frameRange.outFrame - op.frameRange.inFrame)
                             : op.params.value(QStringLiteral("duration_frames")).toInt(125);
    std::unordered_map<QString, QString> props;
    props[QStringLiteral("xmldata")] = titleXml;
    const QString customDisplayName = op.params.value(QStringLiteral("display_name")).toString().trimmed();
    const QString displayName =
        !customDisplayName.isEmpty() ? customDisplayName : (speakerName.isEmpty() ? QStringLiteral("Lower Third") : QStringLiteral("LT: %1").arg(speakerName));
    const QString binId = ClipCreator::createTitleClip(props, qMax(1, duration), displayName, binModel->getRootFolder()->clipId(), binModel);
    if (binId.isEmpty() || binId == QStringLiteral("-1")) {
        res.message = QStringLiteral("ClipCreator::createTitleClip failed for lower third '%1'").arg(displayName);
        return res;
    }

    // Kdenlive loads the new title producer on a worker thread that holds the producer lock; inserting before it
    // is ready blocked the GUI thread for ever (found in the real app). Let the load finish first, then insert.
    {
        QElapsedTimer waited;
        waited.start();
        auto titleClip = binModel->getClipByBinID(binId);
        while (titleClip && !titleClip->statusReady() && waited.elapsed() < 20000) {
            QCoreApplication::processEvents(QEventLoop::ExcludeUserInputEvents, 50);
            QThread::msleep(5);
        }
        if (!titleClip || !titleClip->statusReady()) {
            res.message = QStringLiteral("The lower-third title '%1' did not finish loading").arg(displayName);
            return res;
        }
    }
    int createdClipId = -1;
    if (!timeline->requestClipInsertion(binId, trackId, op.frameRange.timelineStart, createdClipId, false, true, false, m_txUndo, m_txRedo)) {
        res.message = QStringLiteral("Failed to place lower-third clip '%1' onto track %2").arg(binId).arg(trackId);
        return res;
    }

    if (!op.clipId.trimmed().isEmpty()) {
        m_clipAliases.insert(op.clipId.trimmed(), createdClipId);
    }

    res.applied = true;
    res.createdId = QString::number(createdClipId);
    res.message = QStringLiteral("Placed lower-third '%1' on track %2 at frame %3").arg(displayName).arg(trackId).arg(op.frameRange.timelineStart);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleApplyMask(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    std::shared_ptr<EffectStackModel> stack;
    if (!op.clipId.trimmed().isEmpty()) {
        int clipId = -1;
        if (!resolveClipId(timeline, op.clipId, &clipId)) {
            res.message = QStringLiteral("Unknown clip_id '%1' for apply_mask").arg(op.clipId);
            return res;
        }
        stack = timeline->getClipEffectStack(clipId);
    } else if (!op.trackId.trimmed().isEmpty()) {
        int trackId = -1;
        if (!resolveTrackId(timeline, op.trackId, &trackId)) {
            res.message = QStringLiteral("Unknown track_id '%1' for apply_mask").arg(op.trackId);
            return res;
        }
        stack = timeline->getTrackEffectStackModel(trackId);
    } else {
        stack = timeline->getMasterEffectStackModel();
    }

    if (!stack) {
        res.message = QStringLiteral("Target EffectStackModel unavailable for apply_mask");
        return res;
    }

    const QString mattePath = op.params.value(QStringLiteral("matte_path")).toString().trimmed();
    const QJsonObject maskedEffect = op.params.value(QStringLiteral("masked_effect")).toObject();
    const QString maskedId = maskedEffect.value(QStringLiteral("kdenlive_id")).toString(maskedEffect.value(QStringLiteral("mlt_service")).toString()).trimmed();
    // Mattes are white on the subject; MLT's luma shape makes luma above the threshold transparent. The
    // threshold is the midpoint (100 keeps everything) and the selection is the white region unless the
    // operation is inverted ("outside the subject"). Identical to project_builder.py (pixel-checked renders).
    const QString kMatteThreshold = QStringLiteral("50");
    const QString mltMatteInvert = op.params.value(QStringLiteral("invert")).toBool(false) ? QStringLiteral("0") : QStringLiteral("1");
    if (!mattePath.isEmpty() && !maskedId.isEmpty()) {
        // An effect limited to the matte uses Kdenlive's native mask workflow, exactly as the department's
        // draft builder writes it: mask_start (shape matte) -> the masked effect -> mask_apply.
        for (const QString &id : {QStringLiteral("mask_start-shape"), maskedId, QStringLiteral("mask_apply")}) {
            if (!stack->appendEffectWithUndo(id, m_txUndo, m_txRedo)) {
                res.message = QStringLiteral("EffectStackModel::appendEffectWithUndo failed for mask workflow effect '%1'").arg(id);
                return res;
            }
        }
        if (auto start = stack->getAssetModelById(QStringLiteral("mask_start-shape"))) {
            start->setParameter(QStringLiteral("filter.resource"), mattePath, true);
            start->setParameter(QStringLiteral("filter.mix"), kMatteThreshold, true);
            start->setParameter(QStringLiteral("filter.softness"),
                                QString::number(qBound(0.0, op.params.value(QStringLiteral("feather")).toDouble(0.0) / 100.0, 1.0), 'f', 3), true);
            start->setParameter(QStringLiteral("filter.invert"), mltMatteInvert, true);
            start->setParameter(QStringLiteral("filter.use_luminance"), QStringLiteral("1"), true);
        }
        const QJsonObject props = maskedEffect.value(QStringLiteral("properties")).toObject();
        if (auto eff = props.isEmpty() ? nullptr : stack->getAssetModelById(maskedId)) {
            for (auto it = props.constBegin(); it != props.constEnd(); ++it) {
                eff->setParameter(it.key(), jsonValueToParamString(it.value()), true);
            }
        }
        res.applied = true;
        res.createdId = op.params.value(QStringLiteral("mask_id")).toString(QStringLiteral("mask_start-shape"));
        res.message = QStringLiteral("Applied '%1' through the matte '%2' (native mask workflow)").arg(maskedId, res.createdId);
        return res;
    }
    const QString serviceId = !mattePath.isEmpty() ? QStringLiteral("shape") : QStringLiteral("rotoscoping");
    if (!stack->appendEffectWithUndo(serviceId, m_txUndo, m_txRedo)) {
        res.message = QStringLiteral("EffectStackModel::appendEffectWithUndo failed for mask filter '%1'").arg(serviceId);
        return res;
    }

    if (auto assetModel = stack->getAssetModelById(serviceId)) {
        if (serviceId == QStringLiteral("shape")) {
            assetModel->setParameter(QStringLiteral("resource"), mattePath, true);
            assetModel->setParameter(QStringLiteral("use_luminance"), QStringLiteral("1"), true);
            assetModel->setParameter(QStringLiteral("mix"), kMatteThreshold, true);
            assetModel->setParameter(QStringLiteral("softness"), QString::number(qBound(0.0, op.params.value(QStringLiteral("feather")).toDouble(0.0) / 100.0, 1.0), 'f', 3), true);
            assetModel->setParameter(QStringLiteral("invert"), mltMatteInvert, true);
        } else {
            const QString splinesJson = op.params.value(QStringLiteral("splines_json")).toString();
            if (!splinesJson.isEmpty()) {
                assetModel->setParameter(QStringLiteral("spline"), splinesJson, true);
            }
            assetModel->setParameter(QStringLiteral("feather"), QString::number(qMax(0, op.params.value(QStringLiteral("feather")).toInt(0))), true);
            assetModel->setParameter(QStringLiteral("invert"), op.params.value(QStringLiteral("invert")).toBool(false) ? QStringLiteral("1") : QStringLiteral("0"), true);
            const QString opMode = op.params.value(QStringLiteral("operation")).toString(QStringLiteral("write_on_clear"));
            assetModel->setParameter(QStringLiteral("alpha_operation"), opMode, true);
        }
    }

    res.applied = true;
    res.createdId = op.params.value(QStringLiteral("mask_id")).toString(serviceId);
    res.message = QStringLiteral("Applied %1 mask '%2' to native EffectStackModel").arg(serviceId, res.createdId);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleAddTransition(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    const QString transitionId = firstNonEmptyString(op.params, {QStringLiteral("transition_id"), QStringLiteral("mlt_service"), QStringLiteral("type")});
    if (transitionId.isEmpty()) {
        res.message = QStringLiteral("add_transition requires params.transition_id");
        return res;
    }

    int trackId = -1;
    const QString trackRef = firstNonEmptyString(op.params, {QStringLiteral("b_track"), QStringLiteral("track_id")});
    if (!resolveTrackId(timeline, trackRef.isEmpty() ? op.trackId : trackRef, &trackId)) {
        res.message = QStringLiteral("Unknown target track for add_transition");
        return res;
    }

    int aTrack = -1;
    const QString aTrackRef = op.params.value(QStringLiteral("a_track")).toString();
    if (!aTrackRef.isEmpty()) {
        resolveTrackId(timeline, aTrackRef, &aTrack);
    }

    const int inFrame = op.params.contains(QStringLiteral("in_frame")) ? op.params.value(QStringLiteral("in_frame")).toInt(0) : op.frameRange.timelineStart;
    const int outFrame = op.params.contains(QStringLiteral("out_frame")) ? op.params.value(QStringLiteral("out_frame")).toInt(inFrame + 25) : op.frameRange.outFrame;
    const int duration = qMax(1, outFrame - inFrame);

    auto transProps = std::make_unique<Mlt::Properties>();
    const QJsonObject propsObj = op.params.value(QStringLiteral("properties")).toObject();
    for (auto it = propsObj.constBegin(); it != propsObj.constEnd(); ++it) {
        transProps->set(it.key().toUtf8().constData(), jsonValueToParamString(it.value()).toUtf8().constData());
    }

    int compId = -1;
    if (!timeline->requestCompositionInsertion(transitionId, trackId, aTrack, inFrame, duration, std::move(transProps), compId, m_txUndo, m_txRedo)) {
        res.message = QStringLiteral("TimelineItemModel::requestCompositionInsertion failed for transition '%1'").arg(transitionId);
        return res;
    }

    res.applied = true;
    res.createdId = QString::number(compId);
    res.message = QStringLiteral("Inserted transition '%1' (id %2) on track %3 at frame %4").arg(transitionId).arg(compId).arg(trackId).arg(inFrame);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleSetClipSpeed(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    int clipId = -1;
    if (!resolveClipId(timeline, op.clipId, &clipId)) {
        res.message = QStringLiteral("Unknown Kdenlive clip_id '%1' for set_clip_speed").arg(op.clipId);
        return res;
    }

    const double speedPercent = op.params.value(QStringLiteral("speed_percent")).toDouble(100.0);
    if (speedPercent <= 0.0 || speedPercent > 10000.0) {
        res.message = QStringLiteral("speed_percent must be in (0, 10000]");
        return res;
    }
    const bool pitchComp = op.params.value(QStringLiteral("pitch_compensate")).toBool(true);

    if (!timeline->requestClipTimeWarp(clipId, speedPercent / 100.0, pitchComp, true, m_txUndo, m_txRedo)) {
        res.message = QStringLiteral("TimelineItemModel::requestClipTimeWarp failed for clip %1").arg(clipId);
        return res;
    }

    res.applied = true;
    res.createdId = QString::number(clipId);
    res.message = QStringLiteral("Set clip %1 speed to %2%").arg(clipId).arg(speedPercent, 0, 'f', 1);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleAddMarker(const std::shared_ptr<TimelineItemModel> &timeline, const TimelineOperation &op)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    const std::shared_ptr<MarkerListModel> guides = timeline->getGuideModel();
    if (!guides) {
        res.message = QStringLiteral("Timeline guide MarkerListModel is unavailable");
        return res;
    }

    const double fps = Core::self()->getCurrentFps() > 0.0 ? Core::self()->getCurrentFps() : 25.0;
    const int frame = op.params.contains(QStringLiteral("frame")) ? op.params.value(QStringLiteral("frame")).toInt(0) : op.frameRange.timelineStart;
    const QString label = firstNonEmptyString(op.params, {QStringLiteral("label"), QStringLiteral("comment"), QStringLiteral("name")});
    const int category = op.params.value(QStringLiteral("category_index")).toInt(-1);
    const GenTime pos(frame, fps);
    // V1.8 T4 fix: use MarkerListModel's 5-arg transactional overload so add_marker composes
    // cleanly into m_txUndo/m_txRedo instead of calling PUSH_UNDO() directly onto Kdenlive's
    // QUndoStack (which otherwise polluted the undo stack during both commits and rollbacks).
    Fun localUndo = []() { return true; };
    Fun localRedo = []() { return true; };
    if (!guides->addMarker(pos, label, category, localUndo, localRedo)) {
        res.message = QStringLiteral("MarkerListModel::addMarker failed at frame %1").arg(frame);
        return res;
    }
    composeUndoRedo(std::move(localUndo), std::move(localRedo));

    res.applied = true;
    res.createdId = QString::number(guides->markerIdAtFrame(frame));
    res.message = QStringLiteral("Added timeline guide marker at frame %1").arg(frame);
    return res;
}

TimelineOperationResult KdenliveTimelineBridge::handleExportSequence(const TimelineOperation &op, const QString &sequenceId)
{
    TimelineOperationResult res;
    res.opId = op.opId;

    const QString outputPath = firstNonEmptyString(op.params, {QStringLiteral("output_path"), QStringLiteral("destination")});
    if (outputPath.isEmpty()) {
        res.message = QStringLiteral("export_sequence requires params.output_path or params.destination");
        return res;
    }

    if (KdenliveDoc *doc = Core::self()->currentDoc(); doc != nullptr) {
        doc->setDocumentProperty(QStringLiteral("bangonpro.last_export_sequence"), sequenceId);
        doc->setDocumentProperty(QStringLiteral("bangonpro.last_export_target"), outputPath);
    }

    res.applied = true;
    res.createdId = QStringLiteral("kdenlive-export-%1").arg(sequenceId);
    res.message = QStringLiteral("Recorded headless export request to '%1'").arg(outputPath);
    res.metadata.insert(QStringLiteral("output_path"), outputPath);
    return res;
}

} // namespace BangOnPro

#endif // BANGONPRO_WITH_KDENLIVE_CORE
