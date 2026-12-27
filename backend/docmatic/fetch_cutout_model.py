"""Fetch the "Remove background" model while the server image is built, check it, and make it fit a browser.

The model is BiRefNet-lite (github.com/ZhengPeng7/BiRefNet, MIT), in the ONNX form published with rembg.
1. `light_birefnet` rebuilds its heaviest steps so that it works in about 2 GB instead of more than 7.
2. Its large weights are kept as 16-bit numbers and turned back into 32-bit as it runs: about 95 MB to download.
Needs the `onnx` package, in the build stage only.
    python fetch_cutout_model.py cutout.onnx
"""
import hashlib
import sys
import urllib.request

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

from light_birefnet import lighten          # beside this file; run as a script


SOURCE = ("https://github.com/danielgatis/rembg/releases/download/v0.0.0/"
          "BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx")
SHA256 = "5600024376f572a557870a5eb0afb1e5961636bef4e1e22132025467d0f03333"


def fetch(target: str) -> None:
    urllib.request.urlretrieve(SOURCE, target)
    with open(target, "rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != SHA256:
            raise SystemExit("The downloaded model is not the expected file.")


def shrink(source: str, target: str) -> None:
    model = onnx.load(source)
    graph = model.graph
    casts, kept = [], []
    for weight in graph.initializer:
        if (weight.data_type != TensorProto.FLOAT or int(np.prod(weight.dims or [1])) < 1024
                or weight.name.startswith("light_grid")):        # places in the picture need full precision
            kept.append(weight)
            continue
        values = numpy_helper.to_array(weight)
        half = numpy_helper.from_array(values.astype(np.float16), weight.name + "_16")
        kept.append(half)
        casts.append(helper.make_node("Cast", [half.name], [weight.name], to=TensorProto.FLOAT,
                                      name=weight.name + "_cast"))
    names = {w.name for w in kept} | {c.output[0] for c in casts}
    inputs = [i for i in graph.input if i.name not in names]
    nodes = casts + list(graph.node)
    del graph.initializer[:], graph.input[:], graph.node[:]
    graph.initializer.extend(kept)
    graph.input.extend(inputs)
    graph.node.extend(nodes)
    onnx.checker.check_model(model)
    onnx.save(model, target)


if __name__ == "__main__":
    fetch(sys.argv[1] + ".full")
    lighten(sys.argv[1] + ".full", sys.argv[1] + ".light")
    shrink(sys.argv[1] + ".light", sys.argv[1])
