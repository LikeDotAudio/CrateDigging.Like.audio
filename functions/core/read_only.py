"""Read-only, no-audio mode (config.READ_ONLY, CRATE_READONLY=1) — the same app, served as the public library.like.audio.

  * nothing changes: every POST / PUT / PATCH / DELETE gets 403 {"error": "read-only"}
  * no audio: the audio stream / waveform routes answer 404 (songs link to Google Drive and the local file instead)
  * reads that would write as a side effect are made plain reads (cover crawler queue, MusicBrainz priority,
    playlist refresh from YouTube, chart refresh)
  * templates get READ_ONLY so the page can say so and hide what can't work
"""
from flask import jsonify, request

import config

NO_AUDIO = ("/api/audio/stream", "/api/audio/peaks", "/api/cbc_playlogs/download", "/api/online_playlists/download")
SIDE_EFFECT_PARAMS = {"/api/online_playlists": ("refresh",), "/api/charts": ("auto",)}


def install(app):
    @app.context_processor
    def _ro():
        return {"READ_ONLY": config.READ_ONLY}

    if not config.READ_ONLY:
        return

    @app.before_request
    def _gate():
        p = request.path
        if p.startswith(NO_AUDIO):
            return jsonify({"error": "no audio on this site", "read_only": True}), 404
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return jsonify({"error": "read-only", "read_only": True}), 403
        for path, params in SIDE_EFFECT_PARAMS.items():
            if p == path and any(request.args.get(x) for x in params):
                args = request.args.copy()
                for x in params:
                    args.pop(x, None)
                request.args = args
