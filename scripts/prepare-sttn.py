"""Build the STTN inference graph from VSR's pinned checkpoint, without PyTorch."""

from __future__ import annotations

import hashlib
import pickletools
from pathlib import Path
import zipfile
import os
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "backend" / "build" / "sttn"
REVISION = "66241f64c1be5ea6673bb33d10862324258e97ad"
WEIGHT_URL = (f"https://raw.githubusercontent.com/YaoFANGUK/video-subtitle-remover/{REVISION}/"
              "backend/models/sttn-auto/infer_model.pth")
WEIGHT_SIZE = 66_271_967
WEIGHT_SHA256 = "c8408c9dd1300bd7000ea3a81b8236db89d9c0f185837781e38283c1e464675b"
PATCHES = [(15, 80), (6, 32), (5, 10), (3, 5)]


def load_weights(file: Path) -> dict[str, np.ndarray]:
    with file.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != WEIGHT_SHA256:
            raise ValueError("Unexpected STTN checkpoint")
        # This fixed archive has one contiguous float storage per parameter.
        # Read only strings from the index, never unpickle or execute the model.
        with zipfile.ZipFile(source) as archive:
            strings = [v for _, v, _ in pickletools.genops(archive.read("archive/data.pkl")) if isinstance(v, str)]
            names = [s for s in strings if s.endswith((".weight", ".bias"))]
            ids = [s for s in strings if s.isdecimal()]
            if len(names) != 112 or len(ids) != len(names):
                raise ValueError("Unexpected STTN weights layout")
            return {
                name: np.frombuffer(archive.read("archive/data/" + key), dtype="<f4")
                for name, key in zip(names, ids, strict=True)
            }


class Graph:
    def __init__(self, weights: dict[str, np.ndarray]):
        self.weights = weights
        self.batch = 6
        self.dtype = np.float16
        self.nodes = []
        self.init = []
        self.constants = {}

    def constant(self, array, dtype=None):
        data = np.asarray(array, dtype=dtype)
        label = "p" + str(len(self.init))
        if data.size < 16:
            key = data.dtype.str, data.shape, data.tobytes()
            if key in self.constants:
                return self.constants[key]
            self.constants[key] = label
        self.init.append(numpy_helper.from_array(data, label))
        return label

    def op(self, kind, *inputs, count=1, **attributes):
        base = "n" + str(len(self.nodes))
        outputs = [base + "_" + str(i) for i in range(count)]
        self.nodes.append(helper.make_node(kind, list(inputs), outputs, name=base, **attributes))
        return outputs[0] if count == 1 else outputs

    def conv(self, x, name, kernel=3, stride=1, dilation=1, activate=True):
        bias = self.weights[name + ".bias"]
        weights = self.weights[name + ".weight"].reshape(len(bias), -1, kernel, kernel)
        x = self.op("Conv", x, self.constant(weights, self.dtype), self.constant(bias, self.dtype),
                    dilations=[dilation] * 2, pads=[kernel // 2 * dilation] * 4, strides=[stride] * 2)
        return self.op("LeakyRelu", x, alpha=0.2) if activate else x

    def reshape(self, x, *shape):
        return self.op("Reshape", x, self.constant(shape, np.int64))

    def attention(self, q, k, v, height, width):
        rows, cols = 30 // height, 160 // width
        tokens = self.batch * rows * cols
        features = 64 * height * width

        def pack(tensor):
            view = self.reshape(tensor, self.batch, 64, rows, height, cols, width)
            patches = self.op("Transpose", view, perm=[0, 2, 4, 1, 3, 5])
            return self.reshape(patches, tokens, features)

        scaled = self.op("Mul", pack(q), self.constant(features ** -0.5, self.dtype))
        logits = self.op("MatMul", scaled, self.op("Transpose", pack(k), perm=[1, 0]))
        values = self.op("MatMul", self.op("Softmax", logits, axis=-1), pack(v))
        unpacked = self.reshape(values, self.batch, rows, cols, 64, height, width)
        return self.reshape(self.op("Transpose", unpacked, perm=[0, 3, 1, 4, 2, 5]), self.batch, 64, 30, 160)

    def block(self, x, index):
        prefix = f"transformer.{index}."
        qkv = []
        for kind in ("query", "key", "value"):
            tensor = self.conv(x, prefix + "attention." + kind + "_embedding", kernel=1, activate=False)
            qkv.append(self.op("Split", tensor, axis=1, count=4))
        heads = [self.attention(q, k, v, h, w) for (q, k, v), (h, w) in zip(zip(*qkv), PATCHES)]
        y = self.conv(self.op("Concat", *heads, axis=1), prefix + "attention.output_linear.0")
        x = self.op("Add", x, y)
        y = self.conv(x, prefix + "feed_forward.conv.0", dilation=2)
        return self.op("Add", x, self.conv(y, prefix + "feed_forward.conv.2"))

    def build(self):
        shape = [self.batch, 120, 640, 3]
        precision = TensorProto.FLOAT16
        x = self.op("Transpose", "frames", perm=[0, 3, 1, 2])
        x = self.op("Cast", x, to=precision)
        x = self.op("Sub", self.op("Mul", x, self.constant(1 / 127.5, self.dtype)), self.constant(1, self.dtype))
        for i in range(4):
            x = self.conv(x, f"encoder.{i*2}", stride=2 if i % 2 == 0 else 1)
        for i in range(8):
            x = self.block(x, i)
        for i in range(4):
            up = i % 2 == 0
            if up:
                x = self.op("Resize", x, "", self.constant([1, 1, 2, 2], np.float32),
                            coordinate_transformation_mode="align_corners", mode="linear")
            x = self.conv(x, f"decoder.{i*2}" + (".conv" if up else ""), activate=i < 3)
        y = self.op("Add", self.op("Tanh", x), self.constant(1, self.dtype))
        y = self.op("Mul", y, self.constant(127.5, self.dtype))
        y = self.op("Transpose", self.op("Cast", y, to=TensorProto.UINT8), perm=[0, 2, 3, 1])
        graph = helper.make_graph(
            self.nodes, "ClipLab-STTN", [helper.make_tensor_value_info("frames", TensorProto.UINT8, shape)],
            [helper.make_tensor_value_info(y, TensorProto.UINT8, shape)], initializer=self.init,
        )
        model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)], ir_version=9)
        onnx.checker.check_model(model)
        return model


def fetch_checkpoint(path: Path) -> None:
    # Fail closed on incomplete or unexpected responses. load_weights verifies
    # the full SHA-256 before interpreting any bytes, including offline inputs.
    with urlopen(WEIGHT_URL, timeout=90) as response, path.open("wb") as target:
        while block := response.read(1024 * 1024):
            if target.tell() + len(block) > WEIGHT_SIZE:
                raise ValueError("Oversized STTN checkpoint")
            target.write(block)
        if target.tell() != WEIGHT_SIZE:
            raise ValueError("Incomplete STTN checkpoint")


def main() -> None:
    DESTINATION.mkdir(parents=True, exist_ok=True)
    local = os.environ.get("CLIPLAB_STTN_CHECKPOINT")
    with TemporaryDirectory(dir=DESTINATION) as temp:
        checkpoint = Path(local) if local else DESTINATION / "infer_model.pth"
        if not checkpoint.exists() and not local:
            part = Path(temp) / "weights.pth"
            fetch_checkpoint(part)
            weights = load_weights(part)
            part.replace(checkpoint)
        else:
            weights = load_weights(checkpoint)
        graph = Path(temp) / "sttn.onnx"
        onnx.save(Graph(weights).build(), graph)
        with graph.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != "61ae03e2b27569ff24f4d436fcf6ff528106bb9c581899ad1568b6a10c57ba62":
            raise ValueError("Unexpected STTN graph. Check the pinned converter dependencies.")
        graph.replace(DESTINATION / graph.name)
        print("Verified STTN graph", digest)


if __name__ == "__main__":
    main()
