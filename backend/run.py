import uvicorn
from app import config
uvicorn.run("app.main:app", host=config.HOST, port=config.PORT)
