import uvicorn

if __name__ == "__main__":
    uvicorn.run("netlab.dashboard.app:app", host="127.0.0.1", port=8080)
