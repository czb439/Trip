#!/bin/bash
echo "=========================================="
echo "  Travel Tracker - 我的旅行足迹"
echo "=========================================="
echo ""

cd "$(dirname "$0")"

# Check Python
if ! command -v python3 &> /dev/null; then
    echo "[Error] Python 3 not found. Please install Python 3.9+"
    exit 1
fi

# Create venv if not exists
if [ ! -d "backend/venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv backend/venv
fi

echo "Activating virtual environment..."
source backend/venv/bin/activate

echo "Installing dependencies..."
pip install -r requirements.txt --quiet

# Initialize database
echo ""
echo "Initializing database..."
python -m backend.seed

# Start server
echo ""
echo "Starting server..."
echo ""
echo "  Open browser: http://localhost:8000"
echo "  API docs:     http://localhost:8000/docs"
echo ""
echo "  Press Ctrl+C to stop"
echo "=========================================="
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
