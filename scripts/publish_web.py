"""Upload only static assets to the manual Amplify branch owned by stack ribbon."""

import io
from pathlib import Path
import urllib.request
import zipfile
import boto3


def publish():
    session = boto3.Session(region_name="ap-south-1")
    outputs = {
        v["OutputKey"]: v["OutputValue"]
        for v in session.client("cloudformation").describe_stacks(StackName="ribbon")["Stacks"][0][
            "Outputs"
        ]
    }
    hosting = session.client("amplify")
    branch = dict(appId=outputs["HostingAppId"], branchName="main")
    web = Path(__file__).resolve().parents[1] / "web"
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in web.rglob("*"):
            if path.name == "config.js":
                continue
            if path.is_file() and path.suffix in {
                ".js",
                ".html",
                ".css",
                ".svg",
                ".mp3",
                ".webp",
                ".txt",
                ".woff2",
            }:
                bundle.write(path, path.relative_to(web))
        bundle.writestr("config.js", f'window.RIBBON_API = "{outputs["ApiUrl"]}";\n')
    job = hosting.create_deployment(**branch)
    request = urllib.request.Request(
        job["zipUploadUrl"],
        archive.getvalue(),
        method="PUT",
        headers={"Content-Type": "application/zip"},
    )
    with urllib.request.urlopen(request, timeout=60):
        hosting.start_deployment(**branch, jobId=job["jobId"])
    print("Started Amplify job", job["jobId"], outputs["WebUrl"])


if __name__ == "__main__":
    publish()
