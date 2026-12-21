"""Only public snapshot files may enter the isolated site-data branch."""
import base64
import hashlib
import json

import httpx
import pytest

from app.services.snapshot import export_snapshot


def blob_sha(content):
    return hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()


class FakeGitHub:
    def __init__(self, *, existing=False, marker=True, fail=None):
        self.requests = []
        self.blobs = {}
        self.trees = {}
        self.commit = "a" * 40 if existing else None
        self.root_tree = "b" * 40
        self.marker = marker
        self.fail = fail
        self.commit_parents = []
        if existing:
            content = b"lithub-public-snapshot-v1\n" if marker else b"other project"
            sha = blob_sha(content)
            self.blobs[sha] = content
            self.trees[self.root_tree] = [{"path": ".lithub-snapshot", "mode": "100644", "type": "blob", "sha": sha}]

    def __call__(self, request):
        self.requests.append(request)
        path = request.url.path.removeprefix("/repos/owner/repo/")
        data = json.loads(request.content) if request.content else {}
        if self.fail and self.fail == (request.method, path):
            return httpx.Response(422, json={"message": "private-token-must-not-appear"})
        if request.method == "GET" and path == "git/ref/heads/site-data":
            return httpx.Response(200, json={"object": {"sha": self.commit}}) if self.commit else httpx.Response(404)
        if request.method == "GET" and path.startswith("git/commits/"):
            return httpx.Response(200, json={"tree": {"sha": self.root_tree}})
        if request.method == "GET" and path.startswith("git/trees/"):
            rows = self.trees.get(path.split('/')[-1], [])
            return httpx.Response(200, json={'tree': [
                {**row, 'size': len(self.blobs[row['sha']])} if row['type'] == 'blob' else row
                for row in rows
            ], 'truncated': False})
        if request.method == "GET" and path.startswith("git/blobs/"):
            raw = self.blobs[path.split("/")[-1]]
            return httpx.Response(200, json={"encoding": "base64", "content": base64.b64encode(raw).decode(), "size": len(raw)})
        if request.method == "POST" and path == "git/blobs":
            raw = base64.b64decode(data["content"])
            sha = blob_sha(raw)
            self.blobs[sha] = raw
            return httpx.Response(201, json={"sha": sha})
        if request.method == "POST" and path == "git/trees":
            sha = hashlib.sha1(request.content).hexdigest()
            old = {row["path"]: row for row in self.trees.get(data.get("base_tree"), [])}
            old.update({row["path"]: row for row in data["tree"]})
            self.trees[sha] = list(old.values())
            return httpx.Response(201, json={"sha": sha})
        if request.method == "POST" and path == "git/commits":
            self.root_tree = data["tree"]
            self.commit_parents.append(data["parents"])
            return httpx.Response(201, json={"sha": hashlib.sha1(request.content).hexdigest()})
        if request.method in ("POST", "PATCH") and path in ("git/refs", "git/refs/heads/site-data"):
            self.commit = data["sha"]
            return httpx.Response(201 if request.method == "POST" else 200, json={"object": {"sha": self.commit}})
        if request.method == "POST" and path == "dispatches":
            return httpx.Response(204)
        return httpx.Response(404)


@pytest.mark.asyncio
async def test_first_publish_uploads_only_validated_metadata_then_dispatches(session_factory, sample_paper, tmp_path):
    from app.services.snapshot_publish import publish_snapshot

    manifest = export_snapshot(session_factory, tmp_path)
    (tmp_path / ".env").write_text("private-token-must-not-appear")
    (tmp_path / "private.db").write_bytes(b"database-secret")
    github = FakeGitHub()
    async with httpx.AsyncClient(transport=httpx.MockTransport(github)) as client:
        result = await publish_snapshot(tmp_path, repository="owner/repo", token="private-token-must-not-appear", client=client)
    assert result == {"state": "dispatched", "commit": github.commit, "revision": manifest["revision"]}
    assert github.requests[-1].url.path.endswith("/dispatches")
    assert all(request.url.host == "api.github.com" for request in github.requests)
    assert all(request.headers["Authorization"] == "Bearer private-token-must-not-appear" for request in github.requests)
    uploaded = b"\n".join(github.blobs.values())
    assert b"private-token-must-not-appear" not in uploaded
    assert b"database-secret" not in uploaded
    assert b"note" not in uploaded
    assert not any("/main" in request.url.path or b'"force":true' in request.content for request in github.requests)
    event = json.loads(github.requests[-1].content)
    assert event["client_payload"]["snapshot_commit"] == github.commit


@pytest.mark.asyncio
async def test_unchanged_publish_only_redispatches_without_another_commit(session_factory, sample_paper, tmp_path):
    from app.services.snapshot_publish import publish_snapshot

    export_snapshot(session_factory, tmp_path)
    github = FakeGitHub()
    async with httpx.AsyncClient(transport=httpx.MockTransport(github)) as client:
        first = await publish_snapshot(tmp_path, repository="owner/repo", token="token", client=client)
        commits = sum(request.method == "POST" and request.url.path.endswith("/git/commits") for request in github.requests)
        second = await publish_snapshot(tmp_path, repository="owner/repo", token="token", client=client)
    assert first == second
    assert sum(request.method == "POST" and request.url.path.endswith("/git/commits") for request in github.requests) == commits
    assert sum(request.url.path.endswith("/dispatches") for request in github.requests) == 2


@pytest.mark.asyncio
async def test_update_preserves_previous_files_and_uses_nonforced_ref_update(session_factory, sample_paper, db, tmp_path):
    from app.services.snapshot_publish import publish_snapshot

    first = export_snapshot(session_factory, tmp_path)
    github = FakeGitHub()
    async with httpx.AsyncClient(transport=httpx.MockTransport(github)) as client:
        await publish_snapshot(tmp_path, repository="owner/repo", token="token", client=client)
        sample_paper.title = "Updated metadata"
        db.commit()
        second = export_snapshot(session_factory, tmp_path)
        await publish_snapshot(tmp_path, repository="owner/repo", token="token", client=client)
    root = github.trees[github.root_tree]
    snapshot_tree = github.trees[next(row["sha"] for row in root if row["path"] == "snapshot")]
    paths = {row["path"] for row in snapshot_tree}
    assert first["chunks"][0]["path"] in paths
    assert second["chunks"][0]["path"] in paths
    from app.services.snapshot_reader import reader_entries
    for manifest in (first, second):
        catalog = json.loads((tmp_path / manifest['catalog']['path']).read_text())
        assert {entry['path'] for entry in reader_entries(catalog, tmp_path)} <= paths
    update = next(request for request in reversed(github.requests) if request.method == "PATCH")
    assert json.loads(update.content)["force"] is False


@pytest.mark.asyncio
async def test_single_version_drops_old_files_from_current_tree_but_keeps_parent_commit(
    session_factory, sample_paper, db, tmp_path
):
    from app.services.snapshot_publish import publish_snapshot
    from app.services.snapshot_reader import reader_entries

    first = export_snapshot(session_factory, tmp_path)
    github = FakeGitHub()
    async with httpx.AsyncClient(transport=httpx.MockTransport(github)) as client:
        initial = await publish_snapshot(tmp_path, repository="owner/repo", token="token", client=client)
        sample_paper.title = "Updated single-version snapshot"
        db.commit()
        second = export_snapshot(session_factory, tmp_path)
        result = await publish_snapshot(
            tmp_path, repository="owner/repo", token="token", client=client, keep_previous=False,
        )

    root = github.trees[github.root_tree]
    snapshot_tree = github.trees[next(row["sha"] for row in root if row["path"] == "snapshot")]
    paths = {row["path"] for row in snapshot_tree}
    old_catalog = json.loads((tmp_path / first["catalog"]["path"]).read_text())
    new_catalog = json.loads((tmp_path / second["catalog"]["path"]).read_text())
    old_paths = {"manifest.json", first["catalog"]["path"], *(entry["path"] for entry in first["chunks"])}
    old_paths.update(entry["path"] for entry in reader_entries(old_catalog, tmp_path))
    current_paths = {"manifest.json", second["catalog"]["path"], *(entry["path"] for entry in second["chunks"])}
    current_paths.update(entry["path"] for entry in reader_entries(new_catalog, tmp_path))
    assert paths == current_paths
    assert "previous-manifest.json" not in paths
    assert not (old_paths - current_paths) & paths
    assert result["state"] == "dispatched"
    assert result["revision"] == second["revision"]
    assert github.commit_parents[-1] == [initial["commit"]]
    update = next(request for request in reversed(github.requests) if request.method == "PATCH")
    assert json.loads(update.content)["force"] is False


@pytest.mark.asyncio
async def test_does_not_take_over_unmarked_branch(session_factory, sample_paper, tmp_path):
    from app.services.snapshot_publish import SnapshotPublishError, publish_snapshot

    export_snapshot(session_factory, tmp_path)
    github = FakeGitHub(existing=True, marker=False)
    async with httpx.AsyncClient(transport=httpx.MockTransport(github)) as client:
        with pytest.raises(SnapshotPublishError, match="marker"):
            await publish_snapshot(tmp_path, repository="owner/repo", token="token", client=client)
    assert not any(request.method in ("POST", "PATCH") for request in github.requests)


@pytest.mark.asyncio
@pytest.mark.parametrize("repository,branch,token", [("owner/repo/evil", "site-data", "token"), ("owner/repo", "main", "token"), ("owner/repo", "site-data", ""), ("owner/repo", "site-data", "a\nb")])
async def test_invalid_configuration_makes_no_network_request(session_factory, sample_paper, tmp_path, repository, branch, token):
    from app.services.snapshot_publish import SnapshotPublishError, publish_snapshot

    export_snapshot(session_factory, tmp_path)
    github = FakeGitHub()
    async with httpx.AsyncClient(transport=httpx.MockTransport(github)) as client:
        with pytest.raises(SnapshotPublishError):
            await publish_snapshot(tmp_path, repository=repository, branch=branch, token=token, client=client)
    assert github.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [("POST", "git/blobs"), ("POST", "git/refs"), ("POST", "dispatches")])
async def test_publish_failures_are_sanitized_and_never_claim_success(session_factory, sample_paper, tmp_path, failure):
    from app.services.snapshot_publish import SnapshotPublishError, publish_snapshot

    export_snapshot(session_factory, tmp_path)
    github = FakeGitHub(fail=failure)
    async with httpx.AsyncClient(transport=httpx.MockTransport(github)) as client:
        with pytest.raises(SnapshotPublishError) as error:
            await publish_snapshot(tmp_path, repository="owner/repo", token="private-token-must-not-appear", client=client)
    assert "private-token-must-not-appear" not in str(error.value)
    if failure[1] != "dispatches":
        assert not any(request.url.path.endswith("/dispatches") for request in github.requests)


def test_publication_budget_retains_verified_revisions_below_pages_limit():
    from app.services.snapshot import MAX_FILE_BYTES, MAX_SNAPSHOT_BYTES

    # Measured current/previous public revisions: 3d798240bffd / b1e004556712.
    current_bytes = 665_332_466
    retained_previous_bytes = 239_026_762
    assert current_bytes + retained_previous_bytes <= MAX_SNAPSHOT_BYTES
    # Keep a reserved UI allowance below a conservative decimal 1 GB site limit.
    assert MAX_SNAPSHOT_BYTES + 16 * 1024 * 1024 <= 1_000_000_000
    assert MAX_FILE_BYTES == 8 * 1024 * 1024


@pytest.mark.asyncio
async def test_retained_revision_still_counts_toward_publication_budget(
    session_factory, sample_paper, db, tmp_path, monkeypatch
):
    from app.services import snapshot_publish as module

    export_snapshot(session_factory, tmp_path)
    github = FakeGitHub()
    async with httpx.AsyncClient(transport=httpx.MockTransport(github)) as client:
        await module.publish_snapshot(tmp_path, repository="owner/repo", token="token", client=client)
        sample_paper.title = "Changed title must not discard the previous published revision"
        db.commit()
        export_snapshot(session_factory, tmp_path)
        _, files = module._publication_files(tmp_path)
        monkeypatch.setattr(module, "MAX_SNAPSHOT_BYTES", sum(map(len, files.values())))
        before = len(github.requests)
        with pytest.raises(module.SnapshotPublishError, match="Current and previous snapshots exceed"):
            await module.publish_snapshot(tmp_path, repository="owner/repo", token="token", client=client)
    assert not any(
        request.method == "PATCH" or request.url.path.endswith("/dispatches")
        for request in github.requests[before:]
    )
