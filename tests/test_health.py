from app.db import mongo


def test_health_page_confirms_both_databases(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert "PostgreSQL: available" in response.text
    assert "MongoDB: available" in response.text


def test_unreachable_mongodb_is_reported():
    with mongo.create_client("mongodb://localhost:1") as unreachable:
        assert mongo.is_available(unreachable) is False
