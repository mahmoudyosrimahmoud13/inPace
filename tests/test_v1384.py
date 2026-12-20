"""v1.38.4: a video used by two courses is downloaded once, files copied from another device are picked up, and
deleting one course's videos never deletes a file another course still uses (and the pages say so)."""
import html

from inpace import offline
from tests.test_v119 import FAKE_YTDLP, app, clean_up, fake_tool, home, wait_for  # noqa: F401 (fixtures)

LINKS_B = """# Kubernetes
Kubernetes basics | https://www.youtube.com/watch?v=X48VuDVv0do
"""
LINKS_A = """# Docker
Docker | https://www.youtube.com/watch?v=PrusdhS2lmo
Kubernetes basics | https://www.youtube.com/watch?v=X48VuDVv0do
"""


def _two_courses(v, c):
    c.post("/add/links", data={"title": "DevOps", "links": LINKS_A})
    c.post("/add/links", data={"title": "K8s", "links": LINKS_B})
    a = next(x for x in v.courses() if x.title == "DevOps")
    b = next(x for x in v.courses() if x.title == "K8s")
    return a, b


def _tool(v):
    offline.tool_path(v.home).parent.mkdir(parents=True, exist_ok=True)
    offline.tool_path(v.home).write_bytes(fake_tool("2026.03.03", FAKE_YTDLP))


def test_a_video_in_two_courses_is_downloaded_once(tmp_path, home, monkeypatch):
    monkeypatch.setattr(offline, "free_space", lambda folder: 500 * 1024 ** 3)
    v, c = app(tmp_path)
    a, b = _two_courses(v, c)
    _tool(v)
    c.post(f"/courses/{a.id}/offline/download", data={"quality": "480"})
    wait_for(a.id)
    first = offline.local_file(v, a.id, "X48VuDVv0do")
    assert first
    c.post(f"/courses/{b.id}/offline/download", data={"quality": "480"})
    job = wait_for(b.id)
    assert offline.local_file(v, b.id, "X48VuDVv0do") == first  # the same file, not a second copy
    assert job.get("shared") == 1 and job.get("saved", 0) == 0
    # The Downloads page says it's shared, on both courses
    page = html.unescape(c.get("/downloads").text)
    assert "also used by K8s" in page and "also used by DevOps" in page and "also in K8s" in page
    # Deleting DevOps's videos: its own video goes, the shared one stays for K8s
    r = c.post(f"/downloads/delete/{a.id}")
    assert r.status_code == 200
    assert not offline.local_file(v, a.id, "X48VuDVv0do")
    kept = offline.local_file(v, b.id, "X48VuDVv0do")
    assert kept and kept.exists()
    # It was in DevOps's folder: it moved to K8s's folder, so it isn't left in a folder named after DevOps
    assert "K8s" in str(kept.parent)
    # Now nothing else uses it: deleting K8s's videos deletes the file
    c.post(f"/downloads/delete/{b.id}")
    assert not kept.exists()
    offline.JOBS.clear()


def test_reusing_a_linked_video_preserves_the_original(tmp_path, home, monkeypatch):
    monkeypatch.setattr(offline, "free_space", lambda folder: 500 * 1024 ** 3)
    v, c = app(tmp_path)
    a, b = _two_courses(v, c)
    _tool(v)
    vid = "X48VuDVv0do"
    original = tmp_path / "my videos" / f"Kubernetes basics [{vid}].mp4"
    original.parent.mkdir()
    original.write_bytes(b"my original video")
    c.post(f"/courses/{a.id}/offline/save", data={"folder": str(original.parent), f"file:{vid}": str(original)})
    assert offline.local_file(v, a.id, vid) == original

    c.post(f"/courses/{b.id}/offline/download", data={"quality": "480"})
    assert wait_for(b.id).get("shared") == 1
    assert offline.local_file(v, b.id, vid) == original
    c.post(f"/courses/{a.id}/offline/forget")
    assert offline.local_file(v, a.id, vid) is None
    c.post(f"/downloads/delete-file/{b.id}", data={"video": vid})

    assert offline.local_file(v, b.id, vid) is None
    assert original.read_bytes() == b"my original video"


def test_unlinking_an_older_shared_video_preserves_the_manual_copy(tmp_path, home):
    v, c = app(tmp_path)
    a, b = _two_courses(v, c)
    vid = "X48VuDVv0do"
    original = offline.download_folder(v, a) / f"Kubernetes basics [{vid}].mp4"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"my original video")
    v._set_meta(f"ytfile:{a.id}:{vid}", str(original))
    v._set_meta(f"ytdl:{a.id}:{vid}", "")  # Manually linked in v1.38.4.
    offline.set_local_file(v, b.id, vid, original, downloaded=True)  # The older reuse path marked this as a download.

    c.post(f"/courses/{a.id}/offline/forget")
    assert offline.local_file(v, a.id, vid) is None
    assert offline.local_file(v, b.id, vid) == original
    c.post(f"/downloads/delete-file/{b.id}", data={"video": vid})

    assert offline.local_file(v, b.id, vid) is None
    assert original.read_bytes() == b"my original video"


def test_deleting_one_shared_file_keeps_it(tmp_path, home):
    v, c = app(tmp_path)
    a, b = _two_courses(v, c)
    f = home / "Downloads" / "inPace" / "DevOps" / "Kubernetes basics [X48VuDVv0do].mp4"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"video")
    offline.set_local_file(v, a.id, "X48VuDVv0do", f, downloaded=True)
    offline.set_local_file(v, b.id, "X48VuDVv0do", f, downloaded=True)
    assert offline.shared_courses(v, a) == ["K8s"]
    r = c.post(f"/downloads/delete-file/{a.id}", data={"video": "X48VuDVv0do"})
    assert "another course uses it too" in html.unescape(r.text)
    assert offline.local_file(v, b.id, "X48VuDVv0do")  # K8s still plays it
    # The course page warns before deleting
    c.post(f"/courses/{b.id}/start")
    offline.set_local_file(v, a.id, "X48VuDVv0do", offline.local_file(v, b.id, "X48VuDVv0do"), downloaded=True)
    jid = v.journey_for_course(b.id)
    page = html.unescape(c.get(f"/learn/{jid}").text)
    assert "also used by DevOps. Those are kept for that course." in page


def test_deleting_a_course_keeps_a_shared_file(tmp_path, home):
    v, c = app(tmp_path)
    a, b = _two_courses(v, c)
    f = v.media_dir(a.id) / "videos" / "Kubernetes basics [X48VuDVv0do].mp4"  # inside DevOps's own folder
    f.parent.mkdir(parents=True)
    f.write_bytes(b"video")
    offline.set_local_file(v, a.id, "X48VuDVv0do", f, downloaded=True)
    offline.set_local_file(v, b.id, "X48VuDVv0do", f, downloaded=True)
    c.post(f"/courses/{a.id}/remove")
    p = offline.local_file(v, b.id, "X48VuDVv0do")
    assert p and p.exists() and p.read_bytes() == b"video"


def test_files_copied_from_another_device_are_used(tmp_path, home, monkeypatch):
    monkeypatch.setattr(offline, "free_space", lambda folder: 500 * 1024 ** 3)
    v, c = app(tmp_path)
    a, _b = _two_courses(v, c)
    _tool(v)
    folder = home / "Downloads" / "inPace" / "DevOps"
    folder.mkdir(parents=True)
    copied = folder / "Docker [PrusdhS2lmo].mp4"
    copied.write_bytes(b"copied")
    c.post(f"/courses/{a.id}/offline/download", data={"quality": "480"})
    job = wait_for(a.id)
    assert offline.local_file(v, a.id, "PrusdhS2lmo") == copied and copied.read_bytes() == b"copied"
    assert job.get("found") == 1
    offline.JOBS.clear()
