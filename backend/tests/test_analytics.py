from conftest import ask

from app.nlp import cost_usd, estimate_tokens, lexicon_sentiment


def test_token_and_cost_math():
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("a" * 41) == 11

    class Cfg:
        input_price_per_1m = 0.10
        output_price_per_1m = 0.40
    assert cost_usd(1_000_000, 1_000_000, Cfg()) == 0.5
    assert cost_usd(0, 0, Cfg()) == 0.0


def test_lexicon_sentiment():
    assert lexicon_sentiment("This is great, thank you!") == "positive"
    assert lexicon_sentiment("This is terrible and frustrating") == "negative"
    assert lexicon_sentiment("What is the price?") == "neutral"
    assert lexicon_sentiment("That is not good") == "negative"


def test_feedback_flow(client, conv):
    r = ask(client, conv, "What programs does Alumnx offer?")
    mid = r["assistant_message"]["id"]
    resp = client.post(f"/api/messages/{mid}/feedback", json={"rating": "happy"})
    assert resp.json() == {"message_id": mid, "feedback": "happy"}
    detail = client.get(f"/api/conversations/{conv}").json()
    assert detail["messages"][1]["feedback"] == "happy"
    # Re-rating updates rather than duplicating.
    client.post(f"/api/messages/{mid}/feedback", json={"rating": "not_happy"})
    summary = client.get("/api/analytics/summary").json()
    assert summary["human_feedback"] == {"happy": 0, "neutral": 0, "not_happy": 1, "total": 1}
    assert client.post(f"/api/messages/{mid}/feedback",
                       json={"rating": "meh"}).status_code == 422
    assert client.post("/api/messages/nope/feedback",
                       json={"rating": "happy"}).status_code == 404


def test_analytics_separates_human_and_ai(client, conv):
    r1 = ask(client, conv, "This is great! What is the FDE Talent Hunt?")
    ask(client, conv, "This is terrible. What is the price of the mentorship?")
    client.post(f"/api/messages/{r1['assistant_message']['id']}/feedback",
                json={"rating": "happy"})
    s = client.get("/api/analytics/summary").json()
    assert s["totals"]["questions"] == 2
    assert s["totals"]["total_tokens"] > 0 and s["totals"]["total_cost_usd"] > 0
    assert s["totals"]["avg_cost_per_question_usd"] > 0
    # Human feedback and AI sentiment are separate series.
    assert s["human_feedback"]["total"] == 1 and s["human_feedback"]["happy"] == 1
    assert s["ai_sentiment"]["total"] == 2
    assert s["ai_sentiment"]["positive"] == 1 and s["ai_sentiment"]["negative"] == 1
    stages = {x["stage"] for x in s["token_by_stage"]}
    assert {"retrieval", "generation", "sentiment"} <= stages
    assert s["categories"] and s["daily"] and s["top_questions"]
    assert s["daily"][0]["questions"] == 2

    per_conv = client.get("/api/analytics/conversations").json()["conversations"]
    assert len(per_conv) == 1
    row = per_conv[0]
    assert row["questions"] == 2 and row["tokens"] > 0
    assert row["human_feedback"]["happy"] == 1
    assert row["ai_sentiment"]["positive"] == 1
