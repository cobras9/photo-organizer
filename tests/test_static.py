"""Run with: pip install httpx pytest && pytest tests/test_static.py"""
from fastapi.testclient import TestClient
from backend.app.main import app

def test_api_stats():
    response = TestClient(app).get('/api/stats')
    assert response.status_code == 200
    assert 'files' in response.json()

def test_missing_asset():
    assert TestClient(app).get('/assets/nonexistent.js').status_code == 404
