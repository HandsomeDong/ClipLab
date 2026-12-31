import asyncio
from pathlib import Path

from cliplab_backend.schemas import CreateDownloadTaskRequest, CreateWatermarkTaskRequest, MediaSource, WatermarkRegion
from cliplab_backend.services.events import EventBus
from cliplab_backend.services.resolver import ResolverService
from cliplab_backend.services.task_manager import TaskManager
from cliplab_backend.services.watermark import WatermarkProcessResult
from cliplab_backend.storage.db import Database, LogRepository, TaskRepository


class StubResolverService:
    pass


class StubModelManager:
    pass


def test_repeated_downloads_keep_independent_files_and_tasks(tmp_path, monkeypatch):
    service = ResolverService()
    url = "https://www.douyin.com/video/42"
    monkeypatch.setattr(service.douyin, "resolve_video", lambda source, cookie: MediaSource(
        platform="douyin", shareUrl=source, resolvedId="42", title="sample",
        author="demo", duration=3, downloadUrl="https://www.douyin.com/example"))

    def download(url, output, progress, cookie):
        with Path(output).open("xb") as file:
            file.write(b"fixture")
        return output

    monkeypatch.setattr(service.douyin_downloader, "download", download)

    async def scenario():
        database = Database(tmp_path / "tasks.sqlite3")
        manager = TaskManager(TaskRepository(database), LogRepository(database), EventBus(), service,
                              StubWatermarkService(), StubModelManager())
        await manager.start()
        try:
            tasks = [await manager.create_download_task(CreateDownloadTaskRequest(
                shareUrl=url, outputDirectory=str(tmp_path))) for _ in range(2)]
            await asyncio.wait_for(manager.queue.join(), timeout=5)
            assert tasks[0].id != tasks[1].id
            outputs = [manager.repository.get(task.id) for task in tasks]
            assert all(result.status == "succeeded" for result in outputs)
            assert [Path(result.outputPath).name for result in outputs] == ["sample.mp4", "sample (2).mp4"]
            assert all(Path(result.outputPath).read_bytes() == b"fixture" for result in outputs)
        finally:
            await manager.stop()
            service.close()

    asyncio.run(scenario())


def test_login_is_available_for_resolution_and_download_but_not_persisted(tmp_path, monkeypatch):
    service = ResolverService()
    seen = []
    # macOS creates pytest directories under /private/var. Check the actual
    # fixture value, independent of legitimate paths in the task metadata.
    marker = "cliplab-test-cookie-value"
    cookie_header = f"sample={marker}"

    def resolve(url, cookie):
        seen.append(("resolve", cookie))
        return MediaSource(platform="douyin", shareUrl=url, resolvedId="42", title="demo",
                           author="demo", duration=3, downloadUrl="https://www.douyin.com/example")

    def download(url, output, progress, cookie):
        seen.append(("download", cookie))
        raise ValueError("request header " + cookie)

    monkeypatch.setattr(service.douyin, "resolve_video", resolve)
    monkeypatch.setattr(service.douyin_downloader, "download", download)

    async def scenario():
        database = Database(tmp_path / "tasks.sqlite3")
        manager = TaskManager(TaskRepository(database), LogRepository(database), EventBus(), service,
                              StubWatermarkService(), StubModelManager())
        request = CreateDownloadTaskRequest(shareUrl="https://www.douyin.com/video/42",
                                            outputDirectory=str(tmp_path / "private"), douyinCookie=cookie_header)
        await manager.start()
        try:
            task = await manager.create_download_task(request)
            await asyncio.wait_for(manager.queue.join(), timeout=5)
            assert seen == [("resolve", cookie_header), ("download", cookie_header)]
            assert not request.douyinCookie
            saved = manager.repository.get(task.id)
            assert saved.status == "failed" and saved.metadata["hasDouyinCookie"]
            assert marker not in saved.model_dump_json()
            assert all(marker not in log.model_dump_json() for log in manager.log_repository.list())
        finally:
            await manager.stop()
            service.close()

    asyncio.run(scenario())


class StubWatermarkService:
    def process(self, input_path, output_directory, region, algorithm, progress_callback, mask_mode):
        assert mask_mode == "subtitle"
        progress_callback(90)
        return WatermarkProcessResult(
            output_path=f"{output_directory}/demo_no_watermark.mp4",
            audio_merged=False,
            engine="sttn_directml",
            encoder="h264_nvenc",
            total_frames=123,
            repaired_frames=104,
            warning_message="音轨合并失败，已输出静音视频：demo warning",
        )


def test_task_manager_persists_warning_metadata_for_watermark_tasks(tmp_path):
    async def scenario():
        database = Database(tmp_path / "cliplab.sqlite3")
        repository = TaskRepository(database)
        log_repository = LogRepository(database)
        manager = TaskManager(
            repository=repository,
            log_repository=log_repository,
            event_bus=EventBus(),
            resolver=StubResolverService(),
            watermark_service=StubWatermarkService(),
            model_manager=StubModelManager(),
        )
        await manager.start()
        try:
            task = await manager.create_watermark_task(
                CreateWatermarkTaskRequest(
                    inputPath="/tmp/input.mp4",
                    outputDirectory="/tmp/output",
                    region=WatermarkRegion(x=0.1, y=0.2, width=0.3, height=0.2),
                    algorithm="sttn_auto",
                    maskMode="subtitle",
                )
            )
            await asyncio.wait_for(manager.queue.join(), timeout=2)
            return repository.get(task.id), log_repository.list(limit=20)
        finally:
            await manager.stop()

    task, logs = asyncio.run(scenario())

    assert task is not None
    assert task.status == "succeeded"
    assert task.outputPath == "/tmp/output/demo_no_watermark.mp4"
    assert task.metadata["audioMerged"] is False
    assert task.metadata["maskMode"] == "subtitle"
    assert task.metadata["engine"] == "sttn_directml"
    assert task.metadata["encoder"] == "h264_nvenc"
    assert task.metadata["totalFrames"] == 123
    assert task.metadata["repairedFrames"] == 104
    assert task.metadata["elapsedSeconds"] >= 0
    assert task.metadata["warnings"] == ["音轨合并失败，已输出静音视频：demo warning"]
    assert any(log.level == "warning" and "音轨合并失败" in log.message for log in logs)
