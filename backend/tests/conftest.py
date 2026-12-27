import os, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
os.environ.update(DATABASE_URL="sqlite:///./test.db", SIMULATOR="off", JWT_SECRET="t", ADMIN_PASSWORD="admin123")
if os.path.exists("test.db"): os.remove("test.db")
