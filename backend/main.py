import asyncio
import json
import os
import base64
import shutil
from pathlib import Path

import websockets
from websockets.legacy.protocol import WebSocketCommonProtocol
from websockets.legacy.server import WebSocketServerProtocol

HOST = "us-central1-aiplatform.googleapis.com"
SERVICE_URL = f"wss://{HOST}/ws/google.cloud.aiplatform.v1beta1.LlmBidiService/BidiGenerateContent"

DEBUG = True

# RAG Configuration
DOWNLOADS_DIR = "./downloads"
STORAGE_DIR = "./storage"
RAG_ENABLED = False
document_index = None

# Try to import LlamaIndex components
try:
    from llama_index.core import (
        VectorStoreIndex,
        SimpleDirectoryReader,
        StorageContext,
        load_index_from_storage,
        Settings,
    )
    from llama_index.embeddings.gemini import GeminiEmbedding
    from llama_index.llms.gemini import Gemini
    
    # Check for API key
    GOOGLE_API_KEY = os.environ.get('GOOGLE_API_KEY', '')
    if GOOGLE_API_KEY:
        RAG_ENABLED = True
        print("RAG support enabled")
    else:
        print("Warning: GOOGLE_API_KEY not set, RAG features disabled")
        
except ImportError as e:
    print(f"RAG support disabled - missing dependencies: {e}")
    RAG_ENABLED = False

def build_index(doc_path=DOWNLOADS_DIR):
    """Build or load the document index for RAG."""
    global document_index
    
    if not RAG_ENABLED:
        return None
    
    # Ensure downloads directory exists
    Path(doc_path).mkdir(exist_ok=True)
    
    # Check if there are any documents to index
    if not any(Path(doc_path).iterdir()):
        print("No documents found in downloads directory")
        return None
    
    try:
        # Configure LlamaIndex settings
        Settings.llm = Gemini(api_key=GOOGLE_API_KEY, model_name="models/gemini-2.5-pro")
        Settings.embed_model = GeminiEmbedding(api_key=GOOGLE_API_KEY, model_name="models/text-embedding-004")
        
        if not os.path.exists(STORAGE_DIR):
            # Load the documents and create the index
            documents = SimpleDirectoryReader(doc_path).load_data()
            document_index = VectorStoreIndex.from_documents(documents)
            # Store it for later
            document_index.storage_context.persist(persist_dir=STORAGE_DIR)
        else:
            # Load the existing index
            storage_context = StorageContext.from_defaults(persist_dir=STORAGE_DIR)
            document_index = load_index_from_storage(storage_context)
        
        print("Document index built successfully")
        return document_index
    except Exception as e:
        print(f"Error building index: {e}")
        return None

def query_docs(query):
    """Query the document index with a specific query string."""
    global document_index
    
    if not RAG_ENABLED:
        return "RAG features are not enabled. Please set GOOGLE_API_KEY environment variable."
    
    if document_index is None:
        document_index = build_index()
    
    if document_index is None:
        return "No documents have been uploaded yet. Please upload a PDF first."
    
    try:
        query_engine = document_index.as_query_engine()
        response = query_engine.query(query)
        response_text = str(response)
        print(f"RAG response: {response_text[:200]}...")
        return response_text
    except Exception as e:
        print(f"Error querying documents: {e}")
        return f"Error querying documents: {str(e)}"

async def handle_pdf_upload(pdf_data, filename):
    """Handle PDF upload and indexing."""
    if not RAG_ENABLED:
        return {"success": False, "message": "RAG features are not enabled"}
    
    try:
        # Create downloads directory if it doesn't exist
        Path(DOWNLOADS_DIR).mkdir(exist_ok=True)
        
        # Save the PDF file
        file_path = Path(DOWNLOADS_DIR) / filename
        with open(file_path, "wb") as f:
            f.write(pdf_data)
        
        print(f"Saved PDF file to {file_path}")
        
        # Clear existing index and rebuild with new PDF
        if os.path.exists(STORAGE_DIR):
            shutil.rmtree(STORAGE_DIR)
        
        # Rebuild the index
        build_index()
        
        return {"success": True, "message": f"PDF file {filename} has been uploaded and indexed successfully."}
    except Exception as e:
        print(f"Error handling PDF upload: {e}")
        return {"success": False, "message": f"Error uploading PDF: {str(e)}"}

async def proxy_client_to_server(
    client_websocket: WebSocketCommonProtocol, 
    server_websocket: WebSocketCommonProtocol
) -> None:
    """
    Forwards messages from client to server, handling special cases.
    """
    async for message in client_websocket:
        try:
            data = json.loads(message)
            
            # Handle PDF uploads if RAG is enabled
            if RAG_ENABLED and "pdf_upload" in data:
                pdf_info = data["pdf_upload"]
                pdf_data = base64.b64decode(pdf_info["data"])
                result = await handle_pdf_upload(pdf_data, pdf_info.get("filename", "uploaded.pdf"))
                
                # Send confirmation back to client
                await client_websocket.send(json.dumps({
                    "pdf_upload_result": result
                }))
                continue
            
            # Add RAG tools to setup message if needed
            if RAG_ENABLED and "setup" in data:
                print("Adding RAG tools to setup message")
                # Define the tool declaration for Gemini
                tool_query_docs = {
                    "function_declarations": [
                        {
                            "name": "query_docs",
                            "description": "Query the uploaded PDF documents with a specific query string.",
                            "parameters": {
                                "type": "OBJECT",
                                "properties": {
                                    "query": {
                                        "type": "STRING",
                                        "description": "The query string to search the document index."
                                    }
                                },
                                "required": ["query"]
                            }
                        }
                    ]
                }
                
                data["setup"]["tools"] = [tool_query_docs]
                
                # Add or append to system instruction
                rag_instruction = """You are a helpful assistant with access to uploaded PDF documents. 
                When users ask questions about the documents, ALWAYS use the query_docs tool to search 
                the uploaded PDFs and base your answers on the information retrieved."""
                
                if "system_instruction" in data["setup"]:
                    if "parts" in data["setup"]["system_instruction"]:
                        current_instruction = data["setup"]["system_instruction"]["parts"][0]["text"]
                        data["setup"]["system_instruction"]["parts"][0]["text"] = f"{current_instruction}\n\n{rag_instruction}"
                else:
                    data["setup"]["system_instruction"] = {
                        "parts": [{"text": rag_instruction}]
                    }
            
            if DEBUG:
                print("Proxying to server: ", json.dumps(data)[:200])
            await server_websocket.send(json.dumps(data))
        except Exception as e:
            print(f"Error processing client message: {e}")

    await server_websocket.close()

async def proxy_server_to_client(
    server_websocket: WebSocketCommonProtocol,
    client_websocket: WebSocketCommonProtocol
) -> None:
    """
    Forwards messages from server to client, handling tool calls.
    """
    async for message in server_websocket:
        try:
            data = json.loads(message)
            
            # Handle tool calls from Gemini
            if RAG_ENABLED and "toolCall" in data:
                print("Received tool call from Gemini")
                tool_call = data["toolCall"]
                if "functionCalls" in tool_call:
                    for function_call in tool_call["functionCalls"]:
                        if function_call["name"] == "query_docs":
                            # Execute the query
                            query = function_call["args"]["query"]
                            print(f"Executing query_docs with query: {query}")
                            result = query_docs(query)
                            
                            # Send function response back to Gemini
                            tool_response = {
                                "toolResponse": {
                                    "functionResponses": [{
                                        "name": "query_docs",
                                        "response": {"result": result}
                                    }]
                                }
                            }
                            print(f"Sending tool response back to Gemini")
                            await server_websocket.send(json.dumps(tool_response))
                            
                            # Don't forward tool calls to client
                            continue
            
            # Forward all other messages to client
            if DEBUG:
                print("Proxying to client: ", json.dumps(data)[:200])
            await client_websocket.send(json.dumps(data))
            
        except Exception as e:
            print(f"Error processing server message: {e}")

    await client_websocket.close()

async def create_proxy(
    client_websocket: WebSocketCommonProtocol, bearer_token: str
) -> None:
    """
    Establishes a WebSocket connection to the server and creates two tasks for
    bidirectional message forwarding between the client and the server.
    """
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {bearer_token}",
    }

    try:
        print(f"Connecting to Gemini API with bearer token: {bearer_token[:20]}...")
        async with websockets.connect(
            SERVICE_URL, additional_headers=headers
        ) as server_websocket:
            print("Connected to Gemini API successfully")
            
            # Create separate proxy tasks for each direction
            client_to_server_task = asyncio.create_task(
                proxy_client_to_server(client_websocket, server_websocket)
            )
            server_to_client_task = asyncio.create_task(
                proxy_server_to_client(server_websocket, client_websocket)
            )
            
            await asyncio.gather(client_to_server_task, server_to_client_task)
            
    except Exception as e:
        print(f"Error in create_proxy: {e}")
        await client_websocket.close()

async def handle_client(client_websocket: WebSocketServerProtocol) -> None:
    """
    Handles a new client connection, expecting the first message to contain a bearer token.
    Establishes a proxy connection to the server upon successful authentication.
    """
    print("New connection...")
    try:
        # Wait for the first message from the client
        auth_message = await asyncio.wait_for(client_websocket.recv(), timeout=5.0)
        auth_data = json.loads(auth_message)

        if "bearer_token" in auth_data:
            bearer_token = auth_data["bearer_token"]
            print(f"Received bearer token: {bearer_token[:20]}...")
        else:
            print("Error: Bearer token not found in the first message.")
            await client_websocket.close(code=1008, reason="Bearer token missing")
            return

        await create_proxy(client_websocket, bearer_token)
    except asyncio.TimeoutError:
        print("Client authentication timeout")
        await client_websocket.close(code=1008, reason="Authentication timeout")
    except Exception as e:
        print(f"Error handling client: {e}")
        await client_websocket.close()

async def main() -> None:
    """
    Starts the WebSocket server and listens for incoming client connections.
    """
    # Initialize the index if documents exist and RAG is enabled
    if RAG_ENABLED and os.path.exists(DOWNLOADS_DIR) and any(Path(DOWNLOADS_DIR).iterdir()):
        print("Initializing document index...")
        build_index()
    
    # For local testing on Windows, use localhost
    # For containerized/Cloud Run deployment, use 0.0.0.0
    host = "localhost" if os.name == 'nt' else "0.0.0.0"
    print(f"Starting WebSocket server on {host}:8080...")
    async with websockets.serve(handle_client, host, 8080):
        print(f"WebSocket server running on {host}:8080 (RAG {'enabled' if RAG_ENABLED else 'disabled'})...")
        await asyncio.Future()

if __name__ == "__main__":
    # Windows compatibility
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())