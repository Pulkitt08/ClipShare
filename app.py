import json
import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from azure.core import MatchConditions
from azure.core.exceptions import ResourceModifiedError, ResourceNotFoundError
from azure.identity import DefaultAzureCredential
from azure.storage.blob import (
    BlobSasPermissions,
    BlobServiceClient,
    ContentSettings,
    generate_blob_sas,
)
from flask import Flask, abort, redirect, render_template, request, session, url_for
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
app.config.update(
    SECRET_KEY=os.environ.get("CLIPSHARE_SECRET_KEY"),
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.environ.get("WEBSITE_SITE_NAME")),
)

REACTIONS = {"like": ("👍", "Like"), "love": ("❤️", "Love"),
             "laugh": ("😂", "Laugh"), "fire": ("🔥", "Fire")}

account_name = os.environ["AZURE_STORAGE_ACCOUNT"]
container_name = "videos"

storage = BlobServiceClient(
    account_url=f"https://{account_name}.blob.core.windows.net",
    credential=DefaultAzureCredential(),
)
container = storage.get_container_client(container_name)


def wants_json():
    return request.accept_mimetypes.best_match(["text/html", "application/json"]) == "application/json"


def require_visitor():
    if not app.secret_key:
        abort(503)
    token = session.get("csrf")
    if not token or request.form.get("csrf") != token:
        abort(403)
    visitor = session.get("visitor")
    if not visitor:
        abort(403)
    return visitor


def read_post(blob):
    download = blob.download_blob()
    return json.loads(download.readall()), download.properties.etag


def post_client(post_id):
    return container.get_blob_client(f"posts/{post_id.hex}.json")


def get_post(blob):
    try:
        return read_post(blob)
    except ResourceNotFoundError:
        abort(404)


def delete_blob(blob):
    try:
        blob.delete_blob()
    except ResourceNotFoundError:
        pass


@app.get("/")
def feed():
    if app.secret_key and "visitor" not in session:
        session["visitor"] = uuid4().hex
        session["csrf"] = uuid4().hex

    posts = []
    for blob in container.list_blobs(include=["metadata"]):
        metadata = blob.metadata or {}
        if blob.name.startswith("posts/") and blob.name.endswith(".json"):
            try:
                post, _ = read_post(container.get_blob_client(blob.name))
            except ResourceNotFoundError:
                continue
            post["can_delete"] = post["owner"] == session.get("visitor")
            post["counts"] = Counter(post["reactions"].values())
            post["my_reaction"] = post["reactions"].get(session.get("visitor"))
            posts.append(post)
        elif blob.name.lower().endswith(".mp4") and "postid" not in metadata:
            posts.append({
                "video": blob.name,
                "title": metadata.get("title") or Path(blob.name).stem.replace("_", " "),
                "created_at": blob.last_modified.isoformat(),
            })
    posts.sort(key=lambda post: datetime.fromisoformat(post["created_at"]), reverse=True)
    return render_template("index.html", posts=posts, reactions=REACTIONS)


@app.post("/upload")
def upload():
    video = request.files.get("video")
    filename = secure_filename(video.filename or "") if video else ""
    title = request.form.get("title", "").strip()
    caption = request.form.get("caption", "").strip()

    if video and (not filename or Path(filename).suffix.lower() != ".mp4"):
        return "Please choose an MP4 file.", 400
    if not (title or caption or video) or len(title) > 100 or len(caption) > 500:
        return "Add a title, caption or MP4. Titles can be up to 100 characters and captions up to 500.", 400

    owner = require_visitor()
    post_id = uuid4()
    blob_name = f"{post_id.hex}.mp4" if video else None
    post = {
        "id": str(post_id),
        "owner": owner,
        "title": title or (Path(filename).stem.replace("_", " ") if video else "Post"),
        "caption": caption,
        "video": blob_name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "reactions": {},
    }
    if video:
        container.get_blob_client(blob_name).upload_blob(
            video.stream,
            content_settings=ContentSettings(content_type="video/mp4"),
            metadata={"postid": post_id.hex},
        )
    try:
        post_client(post_id).upload_blob(
            json.dumps(post), content_settings=ContentSettings(content_type="application/json")
        )
    except Exception:
        if blob_name:
            # A timed-out write may have reached storage. Verify before removing its media.
            try:
                read_post(post_client(post_id))
            except ResourceNotFoundError:
                delete_blob(container.get_blob_client(blob_name))
        raise
    if wants_json():
        return {"redirect_url": url_for("feed")}, 201

    return redirect(url_for("feed"), code=303)


@app.post("/posts/<uuid:post_id>/reactions")
def react(post_id):
    visitor = require_visitor()
    reaction = request.form.get("reaction")
    if reaction not in REACTIONS:
        abort(400)

    blob = post_client(post_id)
    for _ in range(4):
        post, etag = get_post(blob)
        reactions = post["reactions"]
        if request.form.get("remove") == "1":
            if reactions.get(visitor) == reaction:
                reactions.pop(visitor)
        else:
            reactions[visitor] = reaction
        try:
            blob.upload_blob(
                json.dumps(post),
                overwrite=True,
                etag=etag,
                match_condition=MatchConditions.IfNotModified,
                content_settings=ContentSettings(content_type="application/json"),
            )
        except ResourceModifiedError:
            continue
        except ResourceNotFoundError:
            abort(404)
        if wants_json():
            return {"counts": Counter(reactions.values()), "selected": reactions.get(visitor)}
        return redirect(url_for("feed"), code=303)
    abort(409, "The post changed. Try again.")


@app.post("/posts/<uuid:post_id>/delete")
def delete_post(post_id):
    visitor = require_visitor()
    blob = post_client(post_id)
    post, _ = get_post(blob)
    if post["owner"] != visitor:
        abort(403)
    if post["video"]:
        delete_blob(container.get_blob_client(post["video"]))
    delete_blob(blob)
    return redirect(url_for("feed"), code=303)


@app.get("/videos/<filename>")
def play_video(filename):
    if not filename.lower().endswith(".mp4"):
        abort(404)

    now = datetime.now(timezone.utc)
    expiry = now + timedelta(hours=1)
    delegation_key = storage.get_user_delegation_key(
        key_start_time=now - timedelta(minutes=5),
        key_expiry_time=expiry,
    )
    token = generate_blob_sas(
        account_name=account_name,
        container_name=container_name,
        blob_name=filename,
        user_delegation_key=delegation_key,
        permission=BlobSasPermissions(read=True),
        expiry=expiry,
        protocol="https",
    )
    blob = container.get_blob_client(filename)
    response = redirect(f"{blob.url}?{token}")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/health")
def health():
    return {"status": "ok"}


@app.errorhandler(413)
def upload_too_large(error):
    return "Upload too large. Choose an MP4 smaller than 20 MB.", 413


if __name__ == "__main__":
    app.run()
