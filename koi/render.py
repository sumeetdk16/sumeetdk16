"""Draws the koi eating my GitHub contribution graph, and the streak box under it.

Reads the public contribution calendar, renders one seamless 14 second loop at 60fps
in headless Chromium, and writes koi-graph.avif plus a still for reduced motion. The box is a small SVG.
Run by .github/workflows/koi-graph.yml every day.
"""
import argparse, base64, datetime, functools, http.server, io, json, os, subprocess, threading, urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

import imageio_ffmpeg
from PIL import Image, ImageDraw

HERE = Path(__file__).parent
W, H, FPS, LOOP, WEEKS = 1440, 386, 60, 14, 34
N = FPS * LOOP
LEVEL = dict(NONE=0, FIRST_QUARTILE=1, SECOND_QUARTILE=2, THIRD_QUARTILE=3, FOURTH_QUARTILE=4)


def ask(query, **variables):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        json.dumps({"query": query, "variables": variables}).encode(),
        {"Authorization": "bearer " + os.environ["GITHUB_TOKEN"], "Content-Type": "application/json"},
    )
    res = json.load(urllib.request.urlopen(req, timeout=60))
    if res.get("errors"):
        raise SystemExit(f"GitHub API error: {res['errors']}")
    return res["data"]["user"]


CALENDAR = "contributionCalendar{totalContributions weeks{contributionDays{date contributionCount contributionLevel}}}"


def contributions(user):
    """Last year's total and levels for the pond, plus every day since the account began."""
    me = ask("query($u:String!){user(login:$u){createdAt contributionsCollection{%s}}}" % CALENDAR, u=user)
    cal = me["contributionsCollection"]["contributionCalendar"]
    if len(cal["weeks"]) < WEEKS:
        raise SystemExit(f"expected a full year of weeks, got {len(cal['weeks'])}")
    levels = "".join(str(LEVEL[d["contributionLevel"]]) for w in cal["weeks"][-WEEKS:] for d in w["contributionDays"])
    days, now = {}, datetime.datetime.now(datetime.timezone.utc)
    for year in range(int(me["createdAt"][:4]), now.year + 1):
        end = min(now, datetime.datetime(year, 12, 31, 23, 59, 59, tzinfo=datetime.timezone.utc))
        part = ask(
            "query($u:String!,$a:DateTime!,$b:DateTime!){user(login:$u){contributionsCollection(from:$a,to:$b){%s}}}" % CALENDAR,
            u=user, a=f"{year}-01-01T00:00:00Z", b=end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )["contributionsCollection"]["contributionCalendar"]
        for w in part["weeks"]:
            for d in w["contributionDays"]:
                if d["date"].startswith(str(year)):
                    days[d["date"]] = d["contributionCount"]
    for w in cal["weeks"]:  # same source as the pond, so the two always agree
        for d in w["contributionDays"]:
            days[d["date"]] = d["contributionCount"]
    return cal["totalContributions"], levels, days


def streaks(days):
    """(length, first day, last day) of the current and the longest streak."""
    order = sorted(days)
    if order and not days[order[-1]]:
        order.pop()  # today is not over yet, so an empty today does not break a streak
    run, best = [], []
    for d in order:
        run = run + [d] if days[d] else []
        if len(run) > len(best):
            best = run
    return [(len(x), x[0], x[-1]) if x else (0, None, None) for x in (run, best)]


def card(days, dark):
    """The box under the pond: total, current streak, longest streak."""
    bg, line, num, dim, accent = (
        ("#151B23", "#3D444D", "#E6EDF3", "#9198A1", "#F3AC30") if dark
        else ("#F6F8FA", "#D1D9E0", "#1F2328", "#59636E", "#9A0100"))
    current, longest = streaks(days)
    this_year = max(days)[:4]

    def day(d):
        t = datetime.date.fromisoformat(d)
        return f"{t:%b} {t.day}" + ("" if d[:4] == this_year else f", {d[:4]}")

    span = lambda s: f"{day(s[1])} - {day(s[2])}" if s[0] else "none yet"
    active = [d for d in sorted(days) if days[d]]
    t = lambda x, y, size, fill, text, w=400: (
        f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{w}" fill="{fill}" text-anchor="middle">{text}</text>')
    total = f"{sum(days.values()):,}"
    first = datetime.date.fromisoformat(active[0])
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="560" height="190" viewBox="0 0 560 190" role="img" aria-label="{total} total contributions, {current[0]} day current streak, {longest[0]} day longest streak" font-family="-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif">
<rect width="560" height="190" rx="8" fill="{bg}"/>
<path d="M187 28V162M373 28V162" stroke="{line}"/>
{t(94, 80, 28, num, total, 700)}{t(94, 114, 14, dim, "Total Contributions")}{t(94, 142, 12, dim, f"{first:%b} {first.day}, {first.year} - Present")}
<path d="M269.5 31.4A40 40 0 1 0 290.5 31.4" fill="none" stroke="#E02E0B" stroke-width="5" stroke-linecap="round"/>
<path transform="translate(268 14)" fill="#F3AC30" d="M13.5.7s.7 2.7.7 4.800c0 2.100-1.300 3.700-3.400 3.700-2 0-3.600-1.600-3.600-3.700l0-.400C5.200 7.500 4 10.600 4 14c0 4.400 3.600 8 8 8s8-3.600 8-8C20 8.600 17.400 3.800 13.500.7zM11.700 19c-1.800 0-3.200-1.400-3.200-3.100 0-1.600 1-2.800 2.800-3.100 1.800-.4 3.600-1.200 4.600-2.600.4 1.300.6 2.700.6 4.100 0 2.600-2.200 4.700-4.800 4.700z"/>
{t(280, 80, 28, num, current[0], 700)}{t(280, 138, 14, accent, "Current Streak", 700)}{t(280, 162, 12, dim, span(current))}
{t(466, 80, 28, num, longest[0], 700)}{t(466, 114, 14, dim, "Longest Streak")}{t(466, 142, 12, dim, span(longest))}
</svg>
"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def draw(data, frames, out):
    from playwright.sync_api import sync_playwright

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(HERE)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        page = p.chromium.launch(
            channel=os.environ.get("BROWSER_CHANNEL"),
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
        total, levels, days = s["total"], s["levels"], s["days"]
    else:
        total, levels, days = contributions(a.user)
    today = datetime.datetime.now(ZoneInfo("Asia/Kolkata"))
    data = dict(levels=levels, left=f"{total:,} contributions in the last year", right=f"as of {today.day} {today:%B}")
    print(data["left"], data["right"])

    out, tmp = Path(a.out), Path(a.out) / "frames"
    tmp.mkdir(parents=True, exist_ok=True)
    (out / "streak-dark.svg").write_text(card(days, True))
    (out / "streak-light.svg").write_text(card(days, False))
    print("total", sum(days.values()), "current, longest streak", streaks(days))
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
        [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y", "-framerate", str(FPS), "-i", f"{tmp}/%04d.png",
         "-framerate", str(FPS), "-loop", "1", "-i", str(out / "mask.png"), "-filter_complex",
         f"[0:v]scale=out_color_matrix=bt709:out_range=pc,format=yuv420p,setparams=colorspace=bt709:color_primaries=bt709:color_trc=iec61966-2-1:range=pc[c];[1:v]format=gray,setparams=colorspace=bt709:color_primaries=bt709:color_trc=iec61966-2-1:range=pc,trim=end_frame={N}[a]",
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
