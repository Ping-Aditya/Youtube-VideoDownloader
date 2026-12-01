
let pollingTimer = null;

async function downloadVideo() {
    const url = document.getElementById("videoUrl").value.trim();
    const quality = document.getElementById("quality").value;

    const button = document.getElementById("downloadBtn");
    const status = document.getElementById("status");
    const progressContainer = document.getElementById("progressContainer");
    const progressBar = document.getElementById("progressBar");
    const progressText = document.getElementById("progressText");
    const fileLink = document.getElementById("fileLink");

    if (!url) {
        status.textContent = "Please enter a YouTube URL.";
        status.style.color = "red";
        return;
    }

    if (pollingTimer) {
        clearTimeout(pollingTimer);
        pollingTimer = null;
    }

    button.disabled = true;
    button.textContent = "Starting...";
    status.textContent = "Creating your download job...";
    status.style.color = "#333";

    progressContainer.style.display = "block";
    progressBar.style.width = "0%";
    progressText.textContent = "0%";
    fileLink.style.display = "none";

    try {
        const response = await fetch("/download", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({ url, quality })
        });

        const result = await response.json();

        if (!response.ok) {
            throw new Error(result.message || "Unable to start download.");
        }

        status.textContent = "Download job created. Waiting for progress...";

        button.textContent = "Downloading...";

        pollProgress(result.job_id);

    } catch (error) {
        status.textContent = error.message;
        status.style.color = "red";
        button.disabled = false;
        button.textContent = "Download Video";
    }
}


async function pollProgress(jobId) {
    const status = document.getElementById("status");
    const button = document.getElementById("downloadBtn");
    const progressBar = document.getElementById("progressBar");
    const progressText = document.getElementById("progressText");
    const fileLink = document.getElementById("fileLink");

    try {
        const response = await fetch(`/status/${jobId}`);
        const result = await response.json();

        if (!response.ok) {
            throw new Error(result.message || "Unable to check progress.");
        }

        const percentage = result.progress || 0;

        progressBar.style.width = percentage + "%";
        progressText.textContent = percentage + "%";

        status.textContent = result.message;

        if (result.speed) {
            status.textContent += " | Speed: " + result.speed;
        }

        if (result.eta) {
            status.textContent += " | ETA: " + result.eta;
        }

        if (result.status === "completed") {
            status.textContent = "Your video is ready!";
            status.style.color = "green";

            fileLink.href = result.file_url;
            fileLink.style.display = "inline-block";

            button.disabled = false;
            button.textContent = "Download Another Video";
            return;
        }

        if (result.status === "failed") {
            status.textContent = result.error || result.message;
            status.style.color = "red";

            button.disabled = false;
            button.textContent = "Try Again";
            return;
        }

        pollingTimer = setTimeout(() => {
            pollProgress(jobId);
        }, 1000);

    } catch (error) {
        status.textContent = error.message;
        status.style.color = "red";
        button.disabled = false;
        button.textContent = "Try Again";
    }
}
