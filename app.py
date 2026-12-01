import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from azure.identity import DefaultAzureCredential
from azure.storage.blob import (
    BlobSasPermissions,
    BlobServiceClient,
    ContentSettings,
    generate_blob_sas,
)
from flask import Flask, abort, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024

account_name = os.environ["AZURE_STORAGE_ACCOUNT"]
container_name = "videos"

storage = BlobServiceClient(
    account_url=f"https://{account_name}.blob.core.windows.net",
    credential=DefaultAzureCredential(),
)
container = storage.get_container_client(container_name)


@app.get("/")
def feed():
    blobs = sorted(
        container.list_blobs(include=["metadata"]),
        key=lambda blob: blob.last_modified,
        reverse=True,
    )
    videos = [
        {
            "name": blob.name,
            "title": (blob.metadata or {}).get("title")
            or Path(blob.name).stem.replace("_", " "),
        }
        for blob in blobs
        if blob.name.lower().endswith(".mp4")
    ]
    return render_template("index.html", videos=videos)


@app.post("/upload")
def upload():
    video = request.files.get("video")
    filename = secure_filename(video.filename or "") if video else ""

    if not filename or Path(filename).suffix.lower() != ".mp4":
        return "Please choose an MP4 file.", 400

    blob_name = f"{uuid4().hex}.mp4"
    blob = container.get_blob_client(blob_name)
    blob.upload_blob(
        video.stream,
        content_settings=ContentSettings(content_type="video/mp4"),
        metadata={"title": Path(filename).stem.replace("_", " ")},
    )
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