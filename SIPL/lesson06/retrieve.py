"""第六课。建好向量索引后，只需编码新问题。使用预训练模型，全程在云端本地运行。"""

from pathlib import Path
import hashlib
import json
import sys
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer


ROOT = Path(__file__).resolve().parent
MODEL = ROOT.parent / "scratch" / "bge-zh"
WEIGHTS = MODEL / "model_quantized.onnx"
INDEX = ROOT / "lectures.npz"
NOTES = ROOT / "notes.json"
PREFIX = "为这个句子生成表示以用于检索相关文章："


def fingerprint():
    return hashlib.sha256(WEIGHTS.read_bytes()).hexdigest()


def load_encoder():
    tokenizer = Tokenizer.from_file(str(MODEL / "tokenizer.json"))
    if hasattr(tokenizer, "compile"):
        tokenizer = tokenizer.compile()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    net = ort.InferenceSession(str(WEIGHTS), options, providers=["CPUExecutionProvider"])

    def embed(text):
        tokens = tokenizer.encode(text)
        if len(tokens.ids) > 512:
            raise ValueError("单段材料过长，请先按概念拆开，并保留公式的适用条件。")
        inputs = {
            "input_ids": np.array([tokens.ids], dtype=np.int64),
            "attention_mask": np.array([tokens.attention_mask], dtype=np.int64),
            "token_type_ids": np.array([tokens.type_ids], dtype=np.int64),
        }
        # BGE 使用首个标记的向量表示整段，再把它除以自己的长度。
        vector = net.run(["last_hidden_state"], inputs)[0][0, 0]
        return vector / np.linalg.norm(vector)

    return embed


def build_index(notes, embed, model_hash):
    vectors = np.stack([embed(title + "。" + body) for title, body in notes.values()])
    np.savez(INDEX, topics=list(notes), vectors=vectors, model=model_hash,
             source=hashlib.sha256(NOTES.read_bytes()).hexdigest())
    print("索引形状", vectors.shape)


def search(question, embed, topics, vectors):
    query = embed(PREFIX + question)
    scores = vectors @ query   # 都已经归一化，逐行点积即余弦相似度
    return [(topics[i], float(scores[i])) for i in np.argsort(-scores)]


def main():
    notes = json.loads(NOTES.read_text(encoding="utf-8"))
    before = fingerprint()
    embed = load_encoder()
    if "--build" in sys.argv or not INDEX.exists():
        build_index(notes, embed, before)
    with np.load(INDEX, allow_pickle=False) as saved:
        if saved["model"].item() != before or saved["source"].item() != hashlib.sha256(NOTES.read_bytes()).hexdigest():
            raise ValueError("模型或教材有变动，请用 --build 重建索引。")
        topics, vectors = saved["topics"].tolist(), saved["vectors"]
    if "--ask" in sys.argv:
        questions = [(sys.argv[sys.argv.index("--ask") + 1], None)]
    else:
        questions = json.loads((ROOT / "questions.json").read_text(encoding="utf-8"))
    hits = 0
    for q, expected in questions:
        results = search(q, embed, topics, vectors)
        best = results[0][0]
        print(q)
        print("  ", "   ".join(f"{notes[k][0]} {s:.3f}" for k, s in results[:3]))
        if expected:
            hits += int(best == expected)
            print("  预期", notes[expected][0], "✓" if best == expected else "✗")
        else:
            print("  候选讲义", notes[best][1])
    if "--ask" not in sys.argv:
        print(f"首位匹配 {hits}/{len(questions)}")
    assert fingerprint() == before
    print("权重文件校验值未变", before[:12])


if __name__ == "__main__":
    main()
