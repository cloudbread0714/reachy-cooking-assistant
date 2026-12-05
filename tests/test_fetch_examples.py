from vision.fetch_examples import remove_stale


def test_remove_stale_keeps_own_photos(tmp_path):
    for name in ("web_0001.jpg", "web_0002.jpg", "cam_0001.jpg"):
        (tmp_path / name).write_bytes(b"x")
    removed = remove_stale(tmp_path, {"web_0001.jpg"})
    assert removed == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["cam_0001.jpg", "web_0001.jpg"]
