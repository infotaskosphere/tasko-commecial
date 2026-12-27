"""Make BiRefNet-lite (MIT, github.com/ZhengPeng7/BiRefNet) run in a fraction of the memory.

Its published ONNX file spells out each "deformable" convolution as a gather of every sample at once, which needs
more than 7 GB of memory. The same sum is rebuilt here one kernel position at a time: sample (GridSample), weigh,
convolve 1x1, add up. The result is the same numbers; only the working memory changes.
"""
from __future__ import annotations

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper


def _blocks(graph) -> dict:
    found = {}
    for node in graph.node:
        parent = node.name.rsplit("/", 1)[0]
        if parent.endswith("atrous_conv"):
            found.setdefault(parent, []).append(node)
    return found


def _parts(graph, nodes) -> dict:
    """The block's picture, offsets, modulator, weight, bias and result."""
    inits = {i.name: i for i in graph.initializer}
    constants = {n.output[0]: n for n in graph.node if n.op_type == "Constant"}
    inside = {o for n in nodes for o in n.output}
    parts = {}
    for node in nodes:
        for name in node.input:
            if not name or name in inside or name in constants:
                continue
            if name in inits and len(inits[name].dims) == 4:
                parts["weight"] = name
            elif name.endswith("offset_conv/Conv_output_0"):
                parts["offset"] = name
            elif name.endswith("modulator_conv/Conv_output_0"):
                parts["modulator"] = name
            elif name not in inits:
                parts["x"] = name
    last = nodes[-1]
    if last.op_type != "Add" or set(parts) != {"x", "offset", "modulator", "weight"}:
        raise ValueError(f"Unexpected block: {nodes[0].name}")
    parts["y"] = last.output[0]
    values = {n.output[0]: numpy_helper.to_array(n.attribute[0].t) for n in constants.values()}
    values.update({k: numpy_helper.to_array(v) for k, v in inits.items() if k in last.input})
    bias = [values[i] for i in last.input if i in values]
    parts["bias"] = bias[0].reshape(-1).astype(np.float32) if bias else None
    return parts


def _grids(size: tuple) -> list:
    """Every pixel's own place, in the -1..1 coordinates GridSample wants. One pair serves all blocks of a size."""
    height, width = size
    ys, xs = np.meshgrid(np.arange(height, dtype=np.float32), np.arange(width, dtype=np.float32), indexing="ij")
    return [numpy_helper.from_array((xs * 2.0 / (width - 1) - 1.0)[None, None].astype(np.float32), f"light_grid_x_{width}"),
            numpy_helper.from_array((ys * 2.0 / (height - 1) - 1.0)[None, None].astype(np.float32), f"light_grid_y_{height}")]


def _rebuild(prefix: str, parts: dict, weight: np.ndarray, size: tuple) -> tuple:
    out_channels, _, kh, kw = weight.shape
    height, width = size
    nodes, constants = [], []

    def const(name, value):
        constants.append(numpy_helper.from_array(value, f"{prefix}/{name}"))
        return f"{prefix}/{name}"

    def node(op, inputs, name, **more):
        nodes.append(helper.make_node(op, inputs, [f"{prefix}/{name}"], name=f"{prefix}/{name}", **more))
        return f"{prefix}/{name}"

    two = const("two", np.array(2.0, np.float32))
    mask = node("Mul", [node("Sigmoid", [parts["modulator"]], "sigmoid"), two], "mask")
    total = None
    for k in range(kh * kw):
        row, column = divmod(k, kw)
        starts = const(f"s{k}", np.array([2 * k], np.int64))
        middle = const(f"m{k}", np.array([2 * k + 1], np.int64))
        ends = const(f"e{k}", np.array([2 * k + 2], np.int64))
        axis = const(f"a{k}", np.array([1], np.int64))
        dy = node("Slice", [parts["offset"], starts, middle, axis], f"dy{k}")
        dx = node("Slice", [parts["offset"], middle, ends, axis], f"dx{k}")
        # where this kernel position looks: the pixel, plus the kernel's own step, plus the learnt offset
        step_x = const(f"px{k}", np.array((column - kw // 2) * 2.0 / (width - 1), np.float32))
        step_y = const(f"py{k}", np.array((row - kh // 2) * 2.0 / (height - 1), np.float32))
        dx = node("Mul", [dx, const(f"kx{k}", np.array(2.0 / (width - 1), np.float32))], f"sx{k}")
        dy = node("Mul", [dy, const(f"ky{k}", np.array(2.0 / (height - 1), np.float32))], f"sy{k}")
        gx = node("Add", [node("Add", [dx, f"light_grid_x_{width}"], f"ax{k}"), step_x], f"gx{k}")
        gy = node("Add", [node("Add", [dy, f"light_grid_y_{height}"], f"ay{k}"), step_y], f"gy{k}")
        if total is not None:
            # Look here only after the last position has been added in: otherwise every sample is made first and
            # held at once, which is the very memory this is here to save.
            corner = const(f"from{k}", np.zeros(4, np.int64))
            to = const(f"to{k}", np.ones(4, np.int64))
            zero = const(f"zero{k}", np.array(0.0, np.float32))
            done = node("Mul", [node("Slice", [total, corner, to], f"peek{k}"), zero], f"done{k}")
            gx = node("Add", [gx, done], f"after{k}")
        grid = node("Transpose", [node("Concat", [gx, gy], f"g{k}", axis=1), ], f"grid{k}", perm=[0, 2, 3, 1])
        sampled = node("GridSample", [parts["x"], grid], f"sample{k}", mode="bilinear", padding_mode="zeros", align_corners=1)
        one = node("Slice", [mask, const(f"ms{k}", np.array([k], np.int64)), const(f"me{k}", np.array([k + 1], np.int64)), axis], f"mask{k}")
        weighed = node("Mul", [sampled, one], f"weighed{k}")
        part = node("Conv", [weighed, const(f"w{k}", weight[:, :, row:row + 1, column:column + 1].astype(np.float32))],
                    f"conv{k}", kernel_shape=[1, 1])
        total = part if total is None else node("Add", [total, part], f"sum{k}")
    bias = parts["bias"] if parts["bias"] is not None else np.zeros(out_channels, np.float32)
    nodes.append(helper.make_node("Add", [total, const("bias", bias.reshape(1, -1, 1, 1))], [parts["y"]], name=f"{prefix}/out"))
    return nodes, constants


def _size_of(path: str) -> tuple:
    """Height and width the block works at, for a 1024 picture."""
    if "squeeze_module" in path or "decoder_block4" in path:
        return (32, 32)
    for block, side in (("decoder_block3", 64), ("decoder_block2", 128), ("decoder_block1", 256)):
        if block in path:
            return (side, side)
    raise ValueError(f"Unexpected block: {path}")


def lighten(source: str, target: str) -> int:
    model = onnx.load(source)
    graph = model.graph
    inits = {i.name: numpy_helper.to_array(i) for i in graph.initializer if len(i.dims) == 4}
    blocks = _blocks(graph)
    replaced = {}
    constants, grids = [], {}
    for path, nodes in blocks.items():
        parts = _parts(graph, nodes)
        for grid in _grids(_size_of(path)):
            grids[grid.name] = grid
        new, more = _rebuild(path + "/light", parts, inits[parts["weight"]], _size_of(path))
        constants += more
        replaced[nodes[-1].name] = new
    drop = {n.name for nodes in blocks.values() for n in nodes}
    order = []
    for node in graph.node:                       # keep the order the file is read in: each block where its last step was
        if node.name in replaced:
            order += replaced[node.name]
        elif node.name not in drop:
            order.append(node)
    del graph.node[:]
    graph.node.extend(order)
    graph.initializer.extend(constants + list(grids.values()))
    used = {i for n in graph.node for i in n.input}
    kept = [i for i in graph.initializer if i.name in used]
    del graph.initializer[:]
    graph.initializer.extend(kept)
    del graph.value_info[:]
    onnx.save(model, target)
    return len(blocks)
