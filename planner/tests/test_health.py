async def test_health(client):
    r = await client.get("/internal/v1/health")
    assert r.status_code == 200
