import asyncio

import pytest

from agents.wip.chat_topic_clustering.models import embed_texts, label_cluster

pytestmark = pytest.mark.e2e


def test_embed_texts_returns_1536_vector():
    vectors = asyncio.run(embed_texts(["nike running shoes"]))
    assert len(vectors) == 1
    assert len(vectors[0]) == 1536


def test_label_cluster_names_topic_and_brand():
    samples = [
        "user: Are Nike Pegasus good for marathon training?",
        "user: My Nike running shoes wore out after 300 miles, is that normal?",
        "user: Which Nike shoe is best for flat feet when jogging?",
    ]
    label = asyncio.run(label_cluster(samples))
    assert label.topic
    assert "Nike" in label.brands
