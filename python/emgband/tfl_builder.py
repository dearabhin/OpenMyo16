"""Write the streaming decoder straight into a .tflite flatbuffer (no TensorFlow).

One Invoke() = one 20 ms step. LSTM state is explicit: the graph takes
(x, h0, c0, h1, c1, h2, c2) and returns (probs, h0', c0', ...). The firmware
copies the state outputs back to the state inputs after every step. Only
FULLY_CONNECTED, CONCATENATION, SPLIT, LOGISTIC, TANH, MUL, ADD and SOFTMAX
are used, all of which TFLite Micro ships.
"""
import numpy as np
import flatbuffers
from ai_edge_litert import schema_py_generated as S


class _G:
    def __init__(self):
        self.buffers = [S.BufferT()]
        self.tensors, self.ops, self.codes = [], [], []

    def tensor(self, name, shape, data=None, dtype=S.TensorType.FLOAT32):
        t = S.TensorT()
        t.name, t.shape, t.type, t.buffer = name, list(shape), dtype, 0
        if data is not None:
            b = S.BufferT()
            b.data = np.frombuffer(np.ascontiguousarray(data).tobytes(), dtype=np.uint8)
            self.buffers.append(b)
            t.buffer = len(self.buffers) - 1
        self.tensors.append(t)
        return len(self.tensors) - 1

    def op(self, code, ins, outs, opt_type=S.BuiltinOptions.NONE, opt=None):
        if code not in self.codes:
            self.codes.append(code)
        o = S.OperatorT()
        o.opcodeIndex, o.inputs, o.outputs = self.codes.index(code), list(ins), list(outs)
        o.builtinOptionsType, o.builtinOptions = opt_type, opt
        self.ops.append(o)

    def fc(self, name, x, w, b, relu=False):
        opt = S.FullyConnectedOptionsT()
        opt.fusedActivationFunction = (S.ActivationFunctionType.RELU if relu
                                       else S.ActivationFunctionType.NONE)
        out = self.tensor(name, [1, w.shape[0]])
        self.op(S.BuiltinOperator.FULLY_CONNECTED,
                [x, self.tensor(name + "_w", w.shape, w), self.tensor(name + "_b", b.shape, b)],
                [out], S.BuiltinOptions.FullyConnectedOptions, opt)
        return out

    def unary(self, code, name, x, n):
        out = self.tensor(name, [1, n])
        self.op(code, [x], [out])
        return out

    def binary(self, code, name, a, b, n):
        out = self.tensor(name, [1, n])
        if code == S.BuiltinOperator.MUL:
            self.op(code, [a, b], [out], S.BuiltinOptions.MulOptions, S.MulOptionsT())
        else:
            self.op(code, [a, b], [out], S.BuiltinOptions.AddOptions, S.AddOptionsT())
        return out


def build_tflite(w, nlayers=3):
    """w: dict from model.export_weights(). Returns flatbuffer bytes."""
    B = S.BuiltinOperator
    g = _G()
    hid = w["lstm0_w"].shape[0] // 4
    x = g.tensor("x", [1, w["conv_w"].shape[1]])
    st_in = []
    for l in range(nlayers):
        st_in += [g.tensor(f"h{l}_in", [1, hid]), g.tensor(f"c{l}_in", [1, hid])]
    a = g.fc("conv", x, w["conv_w"], w["conv_b"], relu=True)
    axis = g.tensor("axis1", [], np.array(1, dtype=np.int32), S.TensorType.INT32)
    st_out = []
    for l in range(nlayers):
        h, c = st_in[2 * l], st_in[2 * l + 1]
        cat = g.tensor(f"l{l}_cat", [1, w[f"lstm{l}_w"].shape[1]])
        co = S.ConcatenationOptionsT()
        co.axis = 1
        g.op(B.CONCATENATION, [a, h], [cat], S.BuiltinOptions.ConcatenationOptions, co)
        gates = g.fc(f"l{l}_gates", cat, w[f"lstm{l}_w"], w[f"lstm{l}_b"])
        parts = [g.tensor(f"l{l}_g{k}", [1, hid]) for k in "ifgo"]
        so = S.SplitOptionsT()
        so.numSplits = 4
        g.op(B.SPLIT, [axis, gates], parts, S.BuiltinOptions.SplitOptions, so)
        i_ = g.unary(B.LOGISTIC, f"l{l}_i", parts[0], hid)
        f_ = g.unary(B.LOGISTIC, f"l{l}_f", parts[1], hid)
        g_ = g.unary(B.TANH, f"l{l}_g", parts[2], hid)
        o_ = g.unary(B.LOGISTIC, f"l{l}_o", parts[3], hid)
        c2 = g.binary(B.ADD, f"c{l}_out", g.binary(B.MUL, f"l{l}_fc", f_, c, hid),
                      g.binary(B.MUL, f"l{l}_ig", i_, g_, hid), hid)
        h2 = g.binary(B.MUL, f"h{l}_out", o_, g.unary(B.TANH, f"l{l}_tc", c2, hid), hid)
        st_out += [h2, c2]
        a = h2
    logits = g.fc("logits", a, w["head_w"], w["head_b"])
    probs = g.tensor("probs", [1, w["head_w"].shape[0]])
    smo = S.SoftmaxOptionsT()
    smo.beta = 1.0
    g.op(B.SOFTMAX, [logits], [probs], S.BuiltinOptions.SoftmaxOptions, smo)

    sg = S.SubGraphT()
    sg.name, sg.tensors, sg.operators = "step", g.tensors, g.ops
    sg.inputs, sg.outputs = [x] + st_in, [probs] + st_out
    m = S.ModelT()
    m.version, m.description = 3, "openmyo16 streaming CNN+LSTM step"
    m.subgraphs, m.buffers, m.operatorCodes = [sg], g.buffers, []
    for code in g.codes:
        oc = S.OperatorCodeT()
        oc.builtinCode, oc.deprecatedBuiltinCode, oc.version = code, min(code, 127), 1
        m.operatorCodes.append(oc)
    fb = flatbuffers.Builder(1 << 20)
    fb.Finish(m.Pack(fb), file_identifier=b"TFL3")
    return bytes(fb.Output())


def np_step(w, x_flat, state, nlayers=3):
    """Numpy reference of exactly the same step, for verification."""
    sig = lambda v: 1.0 / (1.0 + np.exp(-v))
    a = np.maximum(w["conv_w"] @ x_flat + w["conv_b"], 0.0)
    new = []
    for l in range(nlayers):
        h, c = state[2 * l], state[2 * l + 1]
        gt = w[f"lstm{l}_w"] @ np.concatenate([a, h]) + w[f"lstm{l}_b"]
        i, f, g, o = np.split(gt, 4)
        c2 = sig(f) * c + sig(i) * np.tanh(g)
        h2 = sig(o) * np.tanh(c2)
        new += [h2, c2]
        a = h2
    z = w["head_w"] @ a + w["head_b"]
    e = np.exp(z - z.max())
    return e / e.sum(), new
