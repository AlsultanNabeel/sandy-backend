"""The app's view of his background work (phase nine, `features/jobs`), behind the ``jobs`` switch
(404 without it, like no such screen):

  GET  /api/jobs                {jobs: [job]}, newest first
  GET  /api/jobs/<id>           {job}: the line under her message polls it while it runs
  POST /api/jobs/<id>/stop      {job}; 409 not_running
  POST /api/jobs/<id>/seen      {job}

job = {id, title, status (running | done | failed | stopped), steps, line, result, reason, seen,
created_at, ended_at}. Every route is the caller's own tenant; another account's job is 404.
"""
from __future__ import annotations

import functools

from flask import jsonify

from app.api.auth_handlers import require_tenant
from app.features import jobs


def _switched(view):
    @functools.wraps(view)
    def wrapped(*args, claims, **kwargs):
        if not jobs.offered(claims.get("user_id") or ""):
            return jsonify({"error": "not_found"}), 404
        return view(*args, claims=claims, **kwargs)
    return require_tenant(wrapped)


def _missing():
    return jsonify({"error": "not_found"}), 404


def register_jobs_api(app):
    @app.route("/api/jobs", methods=["GET"])
    @_switched
    def api_jobs(claims):
        return jsonify({"jobs": [jobs.public(r) for r in jobs.listed()]}), 200

    @app.route("/api/jobs/<job_id>", methods=["GET"])
    @_switched
    def api_job(claims, job_id):
        row = jobs.get(job_id)
        return (jsonify({"job": jobs.public(row)}), 200) if row else _missing()

    @app.route("/api/jobs/<job_id>/stop", methods=["POST"])
    @_switched
    def api_job_stop(claims, job_id):
        if jobs.get(job_id) is None:
            return _missing()
        row = jobs.stop(job_id)
        if row is None:
            return jsonify({"error": "not_running"}), 409
        return jsonify({"job": jobs.public(row)}), 200

    @app.route("/api/jobs/<job_id>/seen", methods=["POST"])
    @_switched
    def api_job_seen(claims, job_id):
        if jobs.get(job_id) is None:
            return _missing()
        jobs.seen([job_id])
        return jsonify({"job": jobs.public(jobs.get(job_id))}), 200
