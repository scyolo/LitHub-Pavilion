"""Generate resumable offline title candidates using the Argos en-zh model."""
import argparse
import re
import sqlite3
from contextlib import closing
from pathlib import Path


TERMS = {
    'in-context learning': '上下文学习', 'in-context': '上下文', 'training-free': '免训练',
    'tuning-free': '免调参', 'parameter-efficient': '参数高效', 'fine-tuned': '微调后的',
    'generative': '生成式', 'inference-time': '推理时', 'test-time': '测试时',
    'test-time adaptation': '测试时自适应', 'instruction tuning': '指令微调',
    'reasoning': '推理', 'distillation': '蒸馏', 'distilling': '蒸馏', 'sparsity': '稀疏性',
    'sparse': '稀疏', 'embedding': '嵌入', 'embeddings': '嵌入', 'attention heads': '注意力头',
    'sentence embeddings': '句向量', 'attention head': '注意力头', 'agentic': '智能体',
    'agents': '智能体', 'hallucination': '幻觉', 'out-of-distribution': '分布外',
    'data augmentation': '数据增强', 'fine-grained': '细粒度', 'generalization': '泛化',
    'named entity recognition': '命名实体识别', 'disaggregated': '解耦式', 'disaggregation': '解耦',
    'low-latency': '低延迟', 'high-throughput': '高吞吐', 'throughput': '吞吐量', 'latency': '延迟',
    'knowledge base': '知识库', 'knowledge bases': '知识库', 'bandwidth': '带宽',
    'mobile devices': '移动设备', 'edge inference': '边缘推理', 'scheduling': '调度',
    'cloud computing': '云计算', 'resource allocation': '资源分配', 'edge intelligence': '边缘智能',
    'collaborative inference': '协同推理', 'collaborative': '协同', 'distributed': '分布式',
    'parallel computing': '并行计算', 'processing-in-memory': '存内计算', 'memory-efficient': '内存高效',
    'high-level synthesis': '高层次综合', 'batch normalization': '批归一化', 'backdoor': '后门',
    'vision language models': '视觉语言模型', 'vision language model': '视觉语言模型',
    'spiking neural networks': '脉冲神经网络', 'visual grounding': '视觉定位',
    'spatio-temporal': '时空', 'spatiotemporal': '时空', 'semantic alignment': '语义对齐',
    'gaussian splatting': 'Gaussian Splatting', 'gaussian': '高斯', 'monocular': '单目',
    'time-series': '时间序列', 'super-resolution': '超分辨率', 'inpainting': '图像修复',
    'segmentation': '分割', 'image synthesis': '图像合成', 'image generation': '图像生成',
    'conditional': '条件', 'actor-critic': 'Actor-Critic', 'multi-armed bandits': '多臂老虎机',
    'markov': '马尔可夫', 'bayesian': '贝叶斯', 'bootstrap': 'Bootstrap', 'framework': '框架',
    'tensor': '张量', 'tensors': '张量', 'eigenvalue': '特征值', 'polynomials': '多项式',
    'isomorphism': '同构', 'model checking': '模型检测', 'oracle': 'Oracle', 'robust': '鲁棒',
    'robustness': '鲁棒性', 'parallelism': '并行性', 'parallel': '并行', 'pattern mining': '模式挖掘',
    'convolutional': '卷积', 'graphs': '图', 'graph': '图', 'feature extraction': '特征提取',
    'feature selection': '特征选择', 'feature fusion': '特征融合', 'multi-view': '多视图',
    'linear-time': '线性时间', 'outliers': '异常值', 'hierarchical': '分层',
    'gradient-based': '基于梯度的', 'heterogeneity': '异构性', 'neural': '神经',
    'matrices': '矩阵', 'matrix': '矩阵', 'agent': '智能体', 'key-value': 'Key-Value',
    'graph convolution': '图卷积', 'causal inference': '因果推断', 'disentanglement': '解耦',
    'multi-scale': '多尺度', 'multi-objective': '多目标', 'multitask': '多任务',
    'recurrent neural networks': '循环神经网络', 'reinforcement': '强化',
    'human activity recognition': '人体活动识别', 'recurrent': '循环', 'generative ai': '生成式 AI',
    'adaptive': '自适应', 'automatic speech recognition': '自动语音识别', 'pretraining': '预训练',
    'dialogue state tracking': '对话状态跟踪', 'object re-identification': '目标重识别',
    'context-aware': '上下文感知', 'cache compression': '缓存压缩', 'lossless': '无损',
    'residual': '残差', 'zero-copy': '零拷贝', 're-identification': '重识别', 'alignment': '对齐',
    'multi-head': '多头', 'agent-based': '基于智能体的', 'line graph': '线图',
    'mixed precision': '混合精度', 'gradient accumulation': '梯度累积',
    'unsatisfiable cores': '不可满足核', 'unsatisfiable core': '不可满足核',
    'pretrained': '预训练', 'pre-trained': '预训练',
    'multi-gpu': '多 GPU', 'sparse attention': '稀疏注意力', 'batching': '批处理',
    'cache eviction': '缓存驱逐', 'memory footprint': '内存占用', 'quantization': '量化',
    'pruning': '剪枝', 'fine tuning': '微调', 'llm serving': 'LLM 服务',
    'prompt tuning': '提示微调', 'attention': '注意力', 'edge-cloud': '边云',
    'device-cloud': '端云', 'cloud-edge': '云边', 'on-device': '端侧',
    'multi-modal large language models': '多模态大语言模型',
    'random forest': '随机森林', 'generative adversarial networks': '生成对抗网络',
    'video understanding': '视频理解', 'image segmentation': '图像分割',
    'image classification': '图像分类', 'object tracking': '目标跟踪',
    'time series': '时间序列', 'anomaly detection': '异常检测',
    'gradient descent': '梯度下降', 'optimization': '优化', 'backpropagation': '反向传播',
    'knowledge graphs': '知识图谱', 'data mining': '数据挖掘', 'graph learning': '图学习',
    'dynamic programming': '动态规划', 'deep reinforcement learning': '深度强化学习',
    'speech recognition': '语音识别', 'natural language processing': '自然语言处理',
    'recommendation systems': '推荐系统', 'recommender systems': '推荐系统',
    'recommendation': '推荐', 'low-rank': '低秩', 'graph convolutional networks': '图卷积网络',
    'point clouds': '点云', 'point cloud': '点云', 'localization': '定位',
    'domain adaptation': '域适应', 'transfer learning': '迁移学习', 'active learning': '主动学习',
    'self-supervised learning': '自监督学习', 'differential privacy': '差分隐私',
    'autonomous driving': '自动驾驶', 'distributed systems': '分布式系统',
    'retrieval': '检索', 'neural rendering': '神经渲染', 'image restoration': '图像复原',
    'model compression': '模型压缩', 'decoding': '解码', 'prompt': '提示词',
    'kv cache': 'KV Cache', 'kv-cache': 'KV Cache', 'kvcache': 'KV Cache',
    'key-value cache': 'KV Cache', 'key value cache': 'KV Cache',
    'large language models': '大语言模型', 'large language model': '大语言模型',
    'vision-language models': '视觉语言模型', 'vision-language model': '视觉语言模型',
    'language models': '语言模型', 'language model': '语言模型',
    'federated learning': '联邦学习', 'reinforcement learning': '强化学习',
    'deep learning': '深度学习', 'machine learning': '机器学习',
    'contrastive learning': '对比学习', 'continual learning': '持续学习',
    'representation learning': '表示学习', 'self-supervised': '自监督',
    'semi-supervised': '半监督', 'few-shot': '小样本', 'zero-shot': '零样本',
    'knowledge distillation': '知识蒸馏', 'knowledge graph': '知识图谱',
    'foundation models': '基础模型', 'foundation model': '基础模型',
    'neural networks': '神经网络', 'neural network': '神经网络',
    'graph neural networks': '图神经网络', 'graph neural network': '图神经网络',
    'diffusion models': '扩散模型', 'diffusion model': '扩散模型',
    'long-context': '长上下文', 'long context': '长上下文', 'pre-training': '预训练',
    'retrieval-augmented generation': '检索增强生成', 'chain-of-thought': '思维链',
    'speculative decoding': '投机解码', 'inference': '推理', 'offloading': '卸载',
    'multi-agent': '多智能体', 'multi-modal': '多模态', 'multimodal': '多模态',
    'embodied agents': '具身智能体', 'embodied ai': '具身智能', 'fine-tuning': '微调',
    'mobile edge computing': '移动边缘计算', 'edge computing': '边缘计算',
    'edge devices': '边缘设备', 'object detection': '目标检测',
    'semantic segmentation': '语义分割', 'person re-identification': '行人重识别',
    'adversarial': '对抗式', 'gradient': '梯度', 'transformer': 'Transformer',
    'transformers': 'Transformer', 'prefill': 'Prefill', 'token': 'Token', 'tokens': 'Token',
    'attention mechanism': '注意力机制', 'self-attention': '自注意力',
    'hypergraph': '超图', 'clustering': '聚类', 'heterogeneous': '异构',
    'dataset': '数据集', 'datasets': '数据集', 'benchmark': '基准',
    'multi-task': '多任务', 'mixture of experts': '混合专家', 'mixture-of-experts': '混合专家',
}
TERM = re.compile(
    r'(?<![a-zA-Z0-9])(?:(?i:' + '|'.join(map(re.escape, sorted(TERMS, key=len, reverse=True))) +
    r')|[A-Z]{2,}[a-z]?|[A-Za-z0-9]*[a-z][A-Z][A-Za-z0-9]*|[a-zA-Z]+[0-9]+[a-zA-Z0-9]*|\$[^$]+\$)(?![a-zA-Z0-9])'
)
CJK = re.compile('[一-鿿]')
MARKER = re.compile(r'Z\s*(\d+)\s*Q', re.I)


def prepare(title):
    prefix, separator, body = title.partition(':')
    prefix = prefix.strip()
    body = body.strip()
    if separator and len(prefix) <= 32 and ' ' not in prefix:
        prefix += '：'
    else:
        prefix, body = '', title
    terms = []

    def protect(match):
        token = match.group()
        terms.append(TERMS.get(token.lower(), token))
        return f' Z{len(terms)}Q '

    if body.isupper() and len(body.split()) >= 3:
        body = re.sub(r'\b[A-Z]{5,}\b', lambda match: match[0].lower(), body)
    body = body.replace('–', '-').replace('‐', '-')
    masked = ' '.join(TERM.sub(protect, re.sub(r'^(?:A|An|The) ', '', body)).split())
    return prefix, masked, terms


def restore(prefix, translated, terms):
    markers = [int(index) for index in MARKER.findall(translated)]
    if sorted(markers) != list(range(1, len(terms) + 1)):
        return None
    value = MARKER.sub(lambda match: ' ' + terms[int(match[1]) - 1] + ' ', translated)
    value = re.sub(r'(?<=[一-鿿])\s+(?=[一-鿿])', '', value)
    value = re.sub(r'\s*([:,?])\s*', lambda match: {':': '：', ',': '，', '?': '？'}[match[1]], value)
    value = ' '.join(value.split()).strip(' 。.')
    value = re.sub(r'(?<=\d)\. +(?=\d)', '.', value)
    value = re.sub(r'(?<=[A-Za-z0-9]) +- +(?=[A-Za-z0-9])', '-', value)
    value = re.sub(r'(?<=[一-鿿])\s*[-－]\s*(?=[一-鿿])', '', value)
    value = re.sub(r'\s*[-－]\s*感知', '感知', value)
    value = value.replace('排程', '调度').replace('特性提取', '特征提取').replace('重用', '复用')
    value = value.replace('培训', '训练').replace('推论', '推理').replace('神经网路', '神经网络')
    if not CJK.search(value) or '<unk>' in value or re.search(r'(.{2,10})\1{3,}', value) or len(value) > 950:
        return None
    return prefix + value


def translate(titles, model, tokenizer):
    plans = [prepare(title) for title in titles]

    def run(inputs):
        results = model.translate_batch(tokenizer.encode(inputs, out_type=str), beam_size=2,
                                        max_batch_size=48, max_decoding_length=160, repetition_penalty=1.1,
                                        disable_unk=True)
        return [''.join(result.hypotheses[0]).replace('▁', ' ') for result in results]

    results = run([plan[1] for plan in plans])
    output = [restore(prefix, text, terms) for (prefix, _, terms), text in zip(plans, results, strict=True)]
    missing = [index for index, value in enumerate(output) if not value]
    if missing:
        fragments = {}
        joins = {'with': '结合', 'for': '用于', 'of': '的', 'via': '通过', 'and': '与', 'in': '在', 'on': '关于'}
        for index in missing:
            for part in MARKER.split(plans[index][1])[::2]:
                part = part.strip()
                if re.search(r'[A-Za-z]{2}', part) and part.lower() not in joins:
                    fragments[part] = None
        if fragments:
            fragments = dict(zip(fragments, run(list(fragments)), strict=True))
        for index in missing:
            prefix, masked, terms = plans[index]
            pieces = MARKER.split(masked)
            for position in range(0, len(pieces), 2):
                part = pieces[position].strip()
                pieces[position] = fragments.get(part, joins.get(part.lower(), part))
            pieces[1::2] = [f'Z{number}Q' for number in pieces[1::2]]
            output[index] = restore(prefix, ' '.join(pieces), terms)
    return output


def main():
    import ctranslate2
    import sentencepiece

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True, type=Path)
    parser.add_argument('--cache', required=True, type=Path)
    parser.add_argument('--model', required=True, type=Path)
    parser.add_argument('--workers', type=int, default=8)
    args = parser.parse_args()
    tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(args.model / 'sentencepiece.model'))
    model = ctranslate2.Translator(str(args.model / 'model'), compute_type='int8',
                                   inter_threads=args.workers, intra_threads=1)
    with closing(sqlite3.connect(args.database.resolve().as_uri() + '?mode=ro', uri=True)) as source:
        titles = dict.fromkeys(row[0] for row in source.execute('SELECT title FROM papers WHERE title_zh IS NULL'))
    with closing(sqlite3.connect(args.cache)) as cache:
        cache.execute('CREATE TABLE IF NOT EXISTS translations (title TEXT PRIMARY KEY, title_zh TEXT)')
        for title, in cache.execute('SELECT title FROM translations WHERE title_zh IS NOT NULL'):
            titles.pop(title, None)
        pending = sorted(titles, key=len)
        for start in range(0, len(pending), 1024):
            batch = pending[start:start + 1024]
            values = translate(batch, model, tokenizer)
            with cache:
                cache.executemany('INSERT OR REPLACE INTO translations VALUES (?, ?)', zip(batch, values, strict=True))
            if start % 10240 == 0:
                print(start + len(batch), '/', len(pending), flush=True)
        print(cache.execute('SELECT count(*),count(title_zh) FROM translations').fetchone(), flush=True)


if __name__ == '__main__':
    main()
