# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""V1.8 acceptance harness (Liban's T1–T10 gates).

The harness never trusts a pipeline's own report about itself. It reads the native timeline the
pipeline wrote (Kdenlive/MLT XML), measures the source media independently (its own speech
recognition and its own audio-silence analysis), and judges each gate from those measurements.
"""
