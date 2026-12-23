"""Photo album API over features/photo_album (bytes in GridFS, metadata in sandy_photos).

A tag is an album. A group is photos that belong together (a trip, a place, an event, a
person, a day...) with what he told about them; a photo may be in several. Scoped to the
caller; guests get nothing.

  GET /api/photos (?album= ?group= ?q=) · GET /api/photos/albums · GET /api/photos/<id>/file
  POST /api/photos (base64 image + optional name/album/group) · DELETE /api/photos/<id>
  GET /api/photos/groups · POST /api/photos/groups {title, kind, story, people, place, date,
  photo_ids} · PATCH /api/photos/groups/<id> (the same fields, add, remove) ·
  DELETE /api/photos/groups/<id> (its photos stay)
"""

from __future__ import annotations

import base64
import logging

from flask import Response, jsonify, request

from app.api.auth_handlers import require_auth, require_tenant
from app.utils.user_profiles import (
    active_user_profile_context,
    build_user_profile,
    current_user_id,
)

logger = logging.getLogger(__name__)

# Same GridFS bucket as photo_album; by-id routes read it directly.
_FILES_COLLECTION = "sandy_photo_files"

# سقف الرفع (8 ميغا): حد الطلب العام 16 ميغا كبير لهالمسار مع 16 طلب متوازي.
_MAX_PHOTO_BYTES = 8 * 1024 * 1024
# نفس السقف بحروف base64، بنقيسه قبل الفكّ عشان ما نخصّص الذاكرة.
_MAX_PHOTO_B64_CHARS = (_MAX_PHOTO_BYTES // 3 + 1) * 4


def _is_guest(claims) -> bool:
    return claims.get("role") == "guest"


def _gridfs(mongo_db):
    from gridfs import GridFS

    return GridFS(mongo_db, collection=_FILES_COLLECTION)


def _read_bytes(mongo_db, grid_id):
    try:
        return _gridfs(mongo_db).get(grid_id).read()
    except Exception as e:  # noqa: BLE001
        logger.warning("[photos_api] gridfs read failed: %s", e)
        return None


def _delete_bytes(mongo_db, grid_id) -> None:
    try:
        _gridfs(mongo_db).delete(grid_id)
    except Exception as e:  # noqa: BLE001
        logger.debug("[photos_api] gridfs delete: %s", e)


def _serialize(doc) -> dict:
    return {
        "id": str(doc.get("_id", "")),
        "name": (doc.get("name") or "").strip(),
        "caption": (doc.get("ai_caption") or doc.get("user_caption") or "").strip(),
        "tags": [t for t in (doc.get("tags") or []) if t],
        "albums": [a for a in (doc.get("albums") or []) if a],
        "groups": [g for g in (doc.get("groups") or []) if g],
        "created_at": doc.get("created_at") or "",
    }


def _serialize_group(doc, counts) -> dict:
    gid = str(doc["_id"])
    n, cover = counts.get(gid, (0, None))
    return {"id": gid, "title": doc.get("title") or "", "kind": doc.get("kind") or "",
            "story": doc.get("story") or "", "people": list(doc.get("people") or []),
            "place": doc.get("place") or "", "date": doc.get("date") or "",
            "count": n, "cover": cover or ""}


def _ids(value) -> list:
    return [str(v) for v in value] if isinstance(value, list) else []


# Photos a page: `next` (when there are more) goes back as `before`.
_PAGE = 200


def _cursor_time(value) -> str:
    """A photo's `created_at` for the page cursor: as kept (ISO text, which is how
    `save_photo` keeps it), or a datetime written as ISO text in UTC."""
    from datetime import datetime, timezone

    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    return str(value or "")


def _page_cursor(raw):
    """`next` from the page before → ``(created_at, id)``; None for the first page, False
    when it does not read. The time stays text: it is compared with `created_at` as kept."""
    from datetime import datetime

    if not raw:
        return None
    at, sep, photo_id = str(raw).rpartition("|")
    try:
        datetime.fromisoformat(at)
    except ValueError:
        return False
    return (at, photo_id) if sep and photo_id else False


def register_photos_api(app, mongo_db=None):
    from app.features import photo_album

    # Prime the album store in case the agent facade hasn't yet (idempotent).
    if mongo_db is not None and not photo_album.is_available():
        photo_album.init_photo_album(mongo_db)

    @app.route("/api/photos", methods=["GET"])
    @require_auth
    def get_photos(claims):
        if _is_guest(claims):
            return jsonify({"items": []}), 200
        album = (request.args.get("album") or "").strip() or None
        query = (request.args.get("q") or "").strip() or None
        group = (request.args.get("group") or "").strip() or None
        before = _page_cursor(request.args.get("before"))
        if before is False:
            return jsonify({"error": "invalid_cursor"}), 400
        with active_user_profile_context(build_user_profile(claims)):
            uid = current_user_id()
            if not uid:
                return jsonify({"items": []}), 200
            docs = photo_album.find_photos(uid, query=query, tag=album, limit=_PAGE,
                                           before=before or None, group=group)
        out = {"items": [_serialize(d) for d in docs]}
        if len(docs) == _PAGE:
            last = docs[-1]
            out["next"] = f"{_cursor_time(last.get('created_at'))}|{last['_id']}"
        return jsonify(out), 200

    @app.route("/api/photos/albums", methods=["GET"])
    @require_auth
    def get_albums(claims):
        """Distinct tags for this user with photo counts."""
        if _is_guest(claims):
            return jsonify({"items": []}), 200
        with active_user_profile_context(build_user_profile(claims)):
            uid = current_user_id()
            if not uid:
                return jsonify({"items": []}), 200
            counts = photo_album.tag_counts(uid)
        items = [
            {"name": name, "count": counts[name]}
            for name in sorted(counts, key=lambda n: (-counts[n], n))
        ]
        return jsonify({"items": items}), 200

    @app.route("/api/photos/<photo_id>/file", methods=["GET"])
    @require_auth
    def get_photo_file(claims, photo_id):
        """Stream one photo's bytes; the lookup only matches this user's photos. ``?size=`` is
        the short side wanted in pixels (the grid's squares): the photo made that small."""
        if _is_guest(claims) or mongo_db is None:
            return jsonify({"error": "not_found"}), 404
        from bson import ObjectId
        from bson.errors import InvalidId

        try:
            oid = ObjectId(photo_id)
        except (InvalidId, TypeError):
            return jsonify({"error": "not_found"}), 404
        with active_user_profile_context(build_user_profile(claims)):
            uid = current_user_id()
            if not uid:
                return jsonify({"error": "not_found"}), 404
            doc = mongo_db["sandy_photos"].find_one({"_id": oid, "chat_id": uid})
            if not doc or doc.get("grid_id") is None:
                return jsonify({"error": "not_found"}), 404
            data = _read_bytes(mongo_db, doc["grid_id"])
        if not data:
            return jsonify({"error": "not_found"}), 404
        side = request.args.get("size", type=int)
        if side:
            data = photo_album.smaller(data, min(max(side, 64), 1024))
        return Response(data, mimetype="image/jpeg")

    @app.route("/api/photos", methods=["POST"])
    @require_tenant
    def add_photo(claims):
        """Add a base64 photo (or data URI); caption/tags are generated in the background."""
        body = request.get_json(silent=True) or {}
        image_b64 = str(body.get("image") or "").strip()
        if not image_b64:
            return jsonify({"error": "image_required"}), 400
        if "," in image_b64 and image_b64.lstrip().startswith("data:"):
            image_b64 = image_b64.split(",", 1)[1]
        if len(image_b64) > _MAX_PHOTO_B64_CHARS:
            logger.warning("[photos_api] upload rejected: %s base64 chars is too big",
                           len(image_b64))
            return jsonify({"error": "image_too_large"}), 413
        try:
            image_bytes = base64.b64decode(image_b64, validate=True)
        except (ValueError, TypeError):
            return jsonify({"error": "bad_image"}), 400
        if not image_bytes:
            return jsonify({"error": "bad_image"}), 400
        if len(image_bytes) > _MAX_PHOTO_BYTES:
            # Whitespace can slip past the character check.
            return jsonify({"error": "image_too_large"}), 413

        name = str(body.get("name") or "").strip() or None
        album = str(body.get("album") or "").strip()
        group = str(body.get("group") or "").strip()

        uid = current_user_id()
        if not uid:
            return jsonify({"error": "forbidden"}), 403
        from app.api.conversations_api import valid_client_id
        from app.api.metering import meter_claims
        # The app's id for this photo: sent again (its answer was lost), it is the one saved.
        sent_as = body.get("id") if valid_client_id(body.get("id")) else None
        known = photo_album.by_file_id(uid, sent_as)
        if known:
            return jsonify({"ok": True, "id": str(known["_id"]), "item": _serialize(known)}), 200
        refusal = meter_claims(claims)
        if refusal:
            return jsonify(refusal[0]), refusal[1]
        saved = photo_album.save_photo(
            uid, image_bytes, file_unique_id=sent_as, name=name, user_caption=name or "",
            albums=[album] if album else None, groups=[group] if group else None,
        )
        if not saved:
            return jsonify({"error": "save_failed"}), 500

        photo_id = saved["_id"]
        photo_album.tag_in_background(photo_id, image_bytes)
        # The photo as the album lists it, so the app shows it first and opens it at once.
        return jsonify({"ok": True, "id": str(photo_id), "item": _serialize(saved)}), 200

    @app.route("/api/photos/groups", methods=["GET"])
    @require_auth
    def get_groups(claims):
        """His groups, newest changed first, each with its photo count and a cover photo."""
        if _is_guest(claims):
            return jsonify({"items": []}), 200
        with active_user_profile_context(build_user_profile(claims)):
            uid = current_user_id()
            if not uid:
                return jsonify({"items": []}), 200
            counts = photo_album.group_counts(uid)
            groups = photo_album.find_groups(uid, limit=500)
        return jsonify({"items": [_serialize_group(g, counts) for g in groups]}), 200

    @app.route("/api/photos/groups", methods=["POST"])
    @require_tenant
    def add_group(claims):
        body = request.get_json(silent=True) or {}
        uid = current_user_id()
        if not uid:
            return jsonify({"error": "forbidden"}), 403
        group = photo_album.save_group(uid, body)
        if group is None:
            return jsonify({"error": "title_required"}), 400
        photo_album.group_photos(uid, str(group["_id"]), add=_ids(body.get("photo_ids")))
        return jsonify({"item": _serialize_group(group, photo_album.group_counts(uid))}), 200

    @app.route("/api/photos/groups/<group_id>", methods=["PATCH"])
    @require_tenant
    def change_group(claims, group_id):
        body = request.get_json(silent=True) or {}
        uid = current_user_id()
        if not uid or photo_album.get_group(uid, group_id) is None:
            return jsonify({"error": "not_found"}), 404
        group = photo_album.save_group(uid, body, group_id=group_id)
        photo_album.group_photos(uid, group_id, add=_ids(body.get("add")),
                                 remove=_ids(body.get("remove")))
        return jsonify({"item": _serialize_group(group, photo_album.group_counts(uid))}), 200

    @app.route("/api/photos/groups/<group_id>", methods=["DELETE"])
    @require_tenant
    def remove_group(claims, group_id):
        uid = current_user_id()
        if not uid or not photo_album.delete_group(uid, group_id):
            return jsonify({"ok": False}), 404
        return jsonify({"ok": True}), 200

    @app.route("/api/photos/<photo_id>", methods=["PATCH"])
    @require_tenant
    def change_photo(claims, photo_id):
        """Rename a photo (``name``) or move it to another album (``album``, empty for none)."""
        body = request.get_json(silent=True) or {}
        uid = current_user_id()
        if not uid:
            return jsonify({"error": "forbidden"}), 403
        name = body.get("name")
        album = body.get("album")
        doc = photo_album.update_photo(
            uid, photo_id,
            name=name if isinstance(name, str) else None,
            albums=([album.strip()] if album.strip() else []) if isinstance(album, str) else None,
        )
        if doc is None:
            return jsonify({"error": "not_found"}), 404
        return jsonify({"item": _serialize(doc)}), 200

    @app.route("/api/photos/<photo_id>", methods=["DELETE"])
    @require_auth
    def delete_photo(claims, photo_id):
        if _is_guest(claims) or mongo_db is None:
            return jsonify({"ok": False}), (403 if _is_guest(claims) else 200)
        from bson import ObjectId
        from bson.errors import InvalidId

        try:
            oid = ObjectId(photo_id)
        except (InvalidId, TypeError):
            return jsonify({"ok": False}), 200
        with active_user_profile_context(build_user_profile(claims)):
            uid = current_user_id()
            if not uid:
                return jsonify({"ok": False}), 403
            doc = mongo_db["sandy_photos"].find_one({"_id": oid, "chat_id": uid})
            if not doc:
                return jsonify({"ok": False}), 404
            if doc.get("grid_id") is not None:
                _delete_bytes(mongo_db, doc["grid_id"])
            res = mongo_db["sandy_photos"].delete_one({"_id": oid, "chat_id": uid})
        return jsonify({"ok": res.deleted_count > 0}), 200
