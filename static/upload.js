const form = document.querySelector("#upload-form");
const progress = document.querySelector("#upload-progress");
const status = document.querySelector("#upload-status");
const button = form.querySelector('button[type="submit"]');

form.addEventListener("submit", (event) => {
    event.preventDefault();

    const data = new FormData(form);
    const request = new XMLHttpRequest();

    button.disabled = true;
    progress.hidden = false;
    progress.value = 0;
    status.textContent = "Publishing post…";

    function showError(message) {
        status.textContent = message;
        progress.hidden = true;
        button.disabled = false;
    }

    request.upload.addEventListener("progress", (event) => {
        if (event.lengthComputable) {
            progress.value = Math.floor((event.loaded / event.total) * 100);
            status.textContent = `Uploading ${progress.value}%`;
        }
    });

    request.upload.addEventListener("load", () => {
        progress.value = 100;
        status.textContent = "Saving post to Azure…";
    });

    request.addEventListener("load", () => {
        if (request.status === 201 && request.response?.redirect_url) {
            status.textContent = "Post published. Opening the feed…";
            window.location.assign(request.response.redirect_url);
        } else if (request.status === 413) {
            showError("The upload is too large. Choose a smaller MP4.");
        } else if (request.status === 400) {
            showError(request.response?.error || "Add a title, caption or valid MP4.");
        } else {
            showError("ClipShare could not confirm the upload. Check the feed before trying again.");
        }
    });

    request.addEventListener("error", () => {
        showError("Connection interrupted. Check the feed before trying again.");
    });

    request.open("POST", form.action);
    request.setRequestHeader("Accept", "application/json");
    request.responseType = "json";
    request.send(data);
});
