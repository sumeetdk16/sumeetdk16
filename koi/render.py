"""Draws the koi eating my GitHub contribution graph.

Reads the public contribution calendar, renders one seamless 14 second loop at 60fps
in headless Chromium, and writes koi-graph.avif plus a still for reduced motion.
Run by .github/workflows/koi-graph.yml every day.
"""
import argparse, base64, datetime, functools, http.server, io, json, os, subprocess, threading, urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw

HERE = Path(__file__).parent
W, H, FPS, LOOP, WEEKS = 1440, 386, 60, 14, 34
N = FPS * LOOP
LEVEL = dict(NONE=0, FIRST_QUARTILE=1, SECOND_QUARTILE=2, THIRD_QUARTILE=3, FOURTH_QUARTILE=4)


def contributions(user):
    q = """query($u:String!){user(login:$u){contributionsCollection{contributionCalendar{
      totalContributions weeks{contributionDays{contributionLevel}}}}}}"""
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        json.dumps({"query": q, "variables": {"u": user}}).encode(),
        {"Authorization": "bearer " + os.environ["GITHUB_TOKEN"], "Content-Type": "application/json"},
    )
    res = json.load(urllib.request.urlopen(req, timeout=60))
    if res.get("errors"):
        raise SystemExit(f"GitHub API error: {res['errors']}")
    cal = res["data"]["user"]["contributionsCollection"]["contributionCalendar"]
    weeks = cal["weeks"]
    if len(weeks) < WEEKS:
        raise SystemExit(f"expected a full year of weeks, got {len(weeks)}")
    levels = "".join(str(LEVEL[d["contributionLevel"]]) for w in weeks[-WEEKS:] for d in w["contributionDays"])
    return cal["totalContributions"], levels


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def draw(data, frames, out):
    from playwright.sync_api import sync_playwright

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(HERE)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        page = p.chromium.launch(
            args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
        ).new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"http://127.0.0.1:{srv.server_port}/pond.html")
        info = page.evaluate("d => init(d)", data)
        for i in frames:
            url = page.evaluate("t => (frame(t), c.toDataURL('image/jpeg', .97))", i / FPS)
            img = Image.open(io.BytesIO(base64.b64decode(url.split(",")[1])))
            img.resize((W, H + 1), Image.LANCZOS).crop((0, 0, W, H)).save(f"{out}/{i:04d}.png", compress_level=1)
        if errors:
            raise RuntimeError(errors)
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default="sumeetdk16")
    ap.add_argument("--out", default="out")
    ap.add_argument("--sample", help="JSON file with total and levels, instead of calling GitHub")
    ap.add_argument("--only", type=int, nargs="*", help="draw just these frames, skip the encode")
    a = ap.parse_args()
    if a.sample:
        s = json.load(open(a.sample))
        total, levels = s["total"], s["levels"]
    else:
        total, levels = contributions(a.user)
    today = datetime.datetime.now(ZoneInfo("Asia/Kolkata"))
    data = dict(levels=levels, left=f"{total:,} contributions in the last year", right=f"as of {today.day} {today:%B}")
    print(data["left"], data["right"])

    out, tmp = Path(a.out), Path(a.out) / "frames"
    tmp.mkdir(parents=True, exist_ok=True)
    if a.only:
        print(draw(data, a.only, tmp))
        return
    jobs = min(4, os.cpu_count() or 1)
    with ProcessPoolExecutor(jobs) as ex:
        for info in ex.map(draw, [data] * jobs, [range(k, N, jobs) for k in range(jobs)], [str(tmp)] * jobs):
            print(info)
    assert len(list(tmp.glob("*.png"))) == N

    mask = Image.new("L", (W * 4, H * 4))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W * 4 - 1, H * 4 - 1), 112, fill=255)
    mask = mask.resize((W, H), Image.LANCZOS)
    mask.save(out / "mask.png")
    still = Image.open(tmp / "0330.png").convert("RGB")
    still.putalpha(mask)
    still.save(out / "koi-graph-still.webp", quality=88)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", f"{tmp}/%04d.png",
         "-framerate", str(FPS), "-loop", "1", "-i", str(out / "mask.png"), "-filter_complex",
         f"[0:v]scale=out_color_matrix=bt709:out_range=pc,format=yuv420p[c];[1:v]format=gray,trim=end_frame={N}[a]",
         "-map", "[c]", "-map", "[a]", "-c:v", "libaom-av1", "-cpu-used:v", "6", "-row-mt", "1", "-tiles", "2x1",
         "-crf:v:0", "27", "-crf:v:1", "18", "-b:v", "0", "-g", "240", "-color_primaries", "bt709",
         "-color_trc", "iec61966-2-1", "-colorspace", "bt709", "-color_range", "pc", "-loop", "0",
         str(out / "koi-graph.avif")], check=True)
    size = (out / "koi-graph.avif").stat().st_size
    print(f"koi-graph.avif {size / 1e6:.1f} MB")
    if not 300_000 < size < 9_000_000:
        raise SystemExit("unexpected file size, keeping the last good version")


if __name__ == "__main__":
    main()
