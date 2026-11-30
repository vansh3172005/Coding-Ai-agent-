from fastapi import FastAPI
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware # New Import
from master_agent import MasterBrain

app = FastAPI()

# --- CORS SETUP ---
# This allows your React app to communicate with this API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In a local dev environment, "*" is fine
    allow_credentials=True,
    allow_methods=["*"],  # Allows POST, GET, etc.
    allow_headers=["*"],
)

# Initialize the MasterBrain
system = MasterBrain()

class Query(BaseModel):
    text: str

@app.get("/")
async def root():
    return {"message": "AI Agent System is Online", "status": "Ready"}

@app.post("/ask")
async def handle_query(query: Query):
    try:
        # Trigger the Plan -> Code -> Review chain
        result = system.process_request(query.text)
        
        # Since process_request now returns a dict, FastAPI 
        # will automatically convert it to a clean JSON object.
        return {
            "status": "success", 
            "output": result
        }
    except Exception as e:
        return {
            "status": "error",
            "message": str(e)
        }

if __name__ == "__main__":
    import uvicorn
    # Keeping it on port 8000
    uvicorn.run(app, host="127.0.0.1", port=8000)