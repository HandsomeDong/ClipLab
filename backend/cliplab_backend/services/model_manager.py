from __future__ import annotations

from dataclasses import dataclass
import importlib.util
from pathlib import Path
import tempfile

import httpx

from cliplab_backend.config import settings
from cliplab_backend.inpaint.subtitle import GRAPH_SHA256, torch_weights, verified_graph
from cliplab_backend.schemas import ModelPackage


@dataclass(frozen=True)
class PackageConfig:
    model_id: str
    filename: str
    source_url: str


class ModelManager:
    def __init__(self) -> None:
        self.download_status: dict[str, str] = {}
        self.registry = {
            "sttn_auto": PackageConfig("sttn_auto", "sttn_auto.pth", settings.sttn_auto_model_url),
            "lama": PackageConfig("lama", "big-lama.pt", settings.lama_model_url),
        }

    def get_runtime_path(self, model_id: str) -> Path:
        if model_id not in self.registry:
            raise ValueError(f"Unknown model package: {model_id}")
        if model_id == "sttn_auto" and (graph := verified_graph()):
            return graph
        return settings.models_dir / self.registry[model_id].filename

    def list_packages(self) -> list[ModelPackage]:
        # Older builds wrote a "sttn_auto.builtin" marker even without weights.
        # Never treat that marker or a partial download as a usable model.
        graph = verified_graph()
        torch = importlib.util.find_spec("torch") is not None
        packages: list[ModelPackage] = []
        for item in self.registry.values():
            path = self.get_runtime_path(item.model_id)
            installed = False
            if item.model_id == "sttn_auto":
                installed = bool(graph or torch_weights())
                if graph:
                    description = "已校验内置权重。去字幕时优先使用 DirectML 显卡加速，任务完成后可查看实际引擎。"
                elif installed:
                    description = "已找到本地 PyTorch 权重，首次修复时加载。"
                else:
                    description = "未找到可用的 STTN 权重和运行环境。仍可使用文字水印和整框修复。"
            else:
                if not item.source_url and not path.is_file():
                    continue
                installed = torch and path.is_file() and path.stat().st_size > 0
                description = "可选的单帧图像修复模型，供本地 PyTorch 环境使用。"
            packages.append(ModelPackage(
                id=item.model_id,
                version="vsr-fp16" if graph and item.model_id == "sttn_auto" else "local",
                size=path.stat().st_size if installed else 0,
                installed=installed,
                downloadStatus="ready" if installed else self.download_status.get(item.model_id, "idle"),
                canDownload=bool(not installed and torch and item.source_url),
                checksum=GRAPH_SHA256 if graph and item.model_id == "sttn_auto" else None,
                description=description,
            ))
        packages.append(ModelPackage(
            id="opencv_motion", version="builtin", size=0, installed=True, downloadStatus="ready",
            description="按文字笔画或选区修补，优先使用同一镜头的邻帧背景。适合小范围文字和图标。",
        ))
        return packages

    async def download(self, model_id: str) -> ModelPackage:
        current = self.list_by_id(model_id)
        if current.installed:
            return current
        if not current.canDownload:
            raise ValueError("当前环境没有可用的模型下载地址或推理依赖。")
        if self.download_status.get(model_id) == "downloading":
            return current
        package = self.registry[model_id]
        destination = self.get_runtime_path(model_id)
        self.download_status[model_id] = "downloading"
        try:
            with tempfile.TemporaryDirectory(dir=destination.parent) as work:
                partial = Path(work) / "model.part"
                async with httpx.AsyncClient(follow_redirects=True, timeout=60) as client:
                    async with client.stream("GET", package.source_url) as response:
                        response.raise_for_status()
                        with partial.open("wb") as output:
                            async for chunk in response.aiter_bytes():
                                output.write(chunk)
                if not partial.stat().st_size:
                    raise ValueError("下载的模型文件为空。")
                partial.replace(destination)
            self.download_status.pop(model_id, None)
        except Exception:
            self.download_status[model_id] = "failed"
            raise
        return self.list_by_id(model_id)

    def list_by_id(self, model_id: str) -> ModelPackage:
        for package in self.list_packages():
            if package.id == model_id:
                return package
        raise ValueError(f"Unknown model package: {model_id}")
