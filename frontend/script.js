window.addEventListener("load", (event) => {
    console.log("Hello Gemini Realtime Demo with RAG!");

    setAvailableCamerasOptions();
    setAvailableMicrophoneOptions();
    
    // Initialize PDF upload handler
    initializePDFUpload();
});

const PROXY_URL = "ws://localhost:8080";  // Note: ws not wss for local
const PROJECT_ID = "vasanth-sandbox-1";
const MODEL = "gemini-2.0-flash-live-preview-04-09";
const API_HOST = "us-central1-aiplatform.googleapis.com";

const accessTokenInput = document.getElementById("token");
const projectInput = document.getElementById("project");
const systemInstructionsInput = document.getElementById("systemInstructions");

CookieJar.init("token");
CookieJar.init("project");
CookieJar.init("systemInstructions");

const disconnected = document.getElementById("disconnected");
const connecting = document.getElementById("connecting");
const connected = document.getElementById("connected");
const speaking = document.getElementById("speaking");

const micBtn = document.getElementById("micBtn");
const micOffBtn = document.getElementById("micOffBtn");
const cameraBtn = document.getElementById("cameraBtn");
const screenBtn = document.getElementById("screenBtn");

const cameraSelect = document.getElementById("cameraSource");
const micSelect = document.getElementById("audioSource");

const geminiLiveApi = new GeminiLiveAPI(PROXY_URL, PROJECT_ID, MODEL, API_HOST);

// PDF Upload Elements
const pdfInput = document.getElementById("pdfInput");
const pdfStatus = document.getElementById("pdfStatus");
const pdfPreviewContainer = document.getElementById("pdf-preview-container");
const pdfPreview = document.getElementById("pdfPreview");

geminiLiveApi.onErrorMessage = (message) => {
    showDialogWithMessage(message);
    setAppStatus("disconnected");
};

// Initialize PDF upload functionality
function initializePDFUpload() {
    pdfInput.addEventListener("change", async (event) => {
        const file = event.target.files[0];
        
        if (file && file.type === "application/pdf") {
            const reader = new FileReader();
            
            reader.onload = async (e) => {
                // Show preview
                pdfPreview.setAttribute("src", e.target.result);
                pdfPreviewContainer.hidden = false;
                
                // Update status
                pdfStatus.textContent = `Uploading ${file.name}...`;
                pdfStatus.className = "pdf-status uploading";
                
                // Convert to base64 and send to backend
                const base64PDF = e.target.result.split(",")[1];
                sendPDFToBackend(base64PDF, file.name);
            };
            
            reader.onerror = (err) => {
                console.error("Error reading PDF file", err);
                pdfStatus.textContent = "Error reading file";
                pdfStatus.className = "pdf-status error";
            };
            
            reader.readAsDataURL(file);
        } else {
            alert("Please select a valid PDF file.");
            pdfInput.value = "";
            pdfStatus.textContent = "";
        }
    });
}

// Send PDF to backend for indexing
function sendPDFToBackend(base64PDF, filename) {
    if (!geminiLiveApi.webSocket || geminiLiveApi.webSocket.readyState !== WebSocket.OPEN) {
        pdfStatus.textContent = "Please connect first";
        pdfStatus.className = "pdf-status error";
        return;
    }
    
    const message = {
        pdf_upload: {
            data: base64PDF,
            filename: filename
        }
    };
    
    geminiLiveApi.sendMessage(message);
    console.log("PDF sent to backend for indexing");
}

// Modified onReceiveResponse to handle PDF upload results and RAG responses
const originalOnReceiveResponse = geminiLiveApi.onReceiveResponse;

geminiLiveApi.onReceiveResponse = (messageResponse) => {
    // Check if this is a PDF upload result
    if (messageResponse.data && typeof messageResponse.data === 'string') {
        try {
            const data = JSON.parse(messageResponse.data);
            if (data.pdf_upload_result) {
                const result = data.pdf_upload_result;
                pdfStatus.textContent = result.message;
                pdfStatus.className = result.success ? "pdf-status success" : "pdf-status error";
                
                if (result.success) {
                    addMessageToChat(`📄 ${result.message}`);
                }
                return;
            }
            
            // Handle RAG responses
            if (data.rag_response) {
                addMessageToChat(`🔍 Query: ${data.rag_response.query}`);
                addMessageToChat(`📚 From Documents: ${data.rag_response.response}`);
                return;
            }
        } catch (e) {
            // Not JSON, handle as regular response
        }
    }
    
    // Handle regular responses
    if (messageResponse.type == "AUDIO") {
        liveAudioOutputManager.playAudioChunk(messageResponse.data);
    } else if (messageResponse.type == "TEXT") {
        console.log("Gemini said: ", messageResponse.data);
        newModelMessage(messageResponse.data);
    }
};

function getSelectedResponseModality() {
    const radioButtons = document.querySelectorAll(
        'md-radio[name="responseModality"]',
    );

    let selectedValue;
    for (const radioButton of radioButtons) {
        if (radioButton.checked) {
            selectedValue = radioButton.value;
            break;
        }
    }
    return selectedValue;
}

function getSystemInstructions() {
    const baseInstructions = systemInstructionsInput.value;
    const ragInstructions = `
    You have access to uploaded PDF documents. When users ask questions about documents,
    use the query_docs tool to search and retrieve relevant information.
    Base your answers on the document content.
    `;
    return baseInstructions ? `${baseInstructions}\n${ragInstructions}` : ragInstructions;
}

function connectBtnClick() {
    setAppStatus("connecting");

    geminiLiveApi.responseModalities = getSelectedResponseModality();
    geminiLiveApi.systemInstructions = getSystemInstructions();

    geminiLiveApi.onConnectionStarted = () => {
        setAppStatus("connected");
        startAudioInput();
    };

    geminiLiveApi.setProjectId(projectInput.value);
    geminiLiveApi.connect(accessTokenInput.value);
}

const liveAudioOutputManager = new LiveAudioOutputManager();

const liveAudioInputManager = new LiveAudioInputManager();

liveAudioInputManager.onNewAudioRecordingChunk = (audioData) => {
    geminiLiveApi.sendAudioMessage(audioData);
};

function addMessageToChat(message) {
    const textChat = document.getElementById("text-chat");
    const newParagraph = document.createElement("p");
    newParagraph.innerHTML = message; // Using innerHTML to support emojis
    textChat.appendChild(newParagraph);
    textChat.scrollTop = textChat.scrollHeight; // Auto-scroll to bottom
}

function newModelMessage(message) {
    addMessageToChat("🤖 " + message);
}

function newUserMessage() {
    const textMessage = document.getElementById("text-message");
    const message = textMessage.value.trim();
    if (!message) return;
    
    addMessageToChat("👤 " + message);
    geminiLiveApi.sendTextMessage(message);
    textMessage.value = "";
}

function startAudioInput() {
    liveAudioInputManager.connectMicrophone();
}

function stopAudioInput() {
    liveAudioInputManager.disconnectMicrophone();
}

function micBtnClick() {
    console.log("micBtnClick");
    stopAudioInput();
    micBtn.hidden = true;
    micOffBtn.hidden = false;
}

function micOffBtnClick() {
    console.log("micOffBtnClick");
    startAudioInput();

    micBtn.hidden = false;
    micOffBtn.hidden = true;
}

const videoElement = document.getElementById("video");
const canvasElement = document.getElementById("canvas");

const liveVideoManager = new LiveVideoManager(videoElement, canvasElement);

const liveScreenManager = new LiveScreenManager(videoElement, canvasElement);

liveVideoManager.onNewFrame = (b64Image) => {
    geminiLiveApi.sendImageMessage(b64Image);
};

liveScreenManager.onNewFrame = (b64Image) => {
    geminiLiveApi.sendImageMessage(b64Image);
};

function startCameraCapture() {
    liveScreenManager.stopCapture();
    liveVideoManager.startWebcam();
}

function startScreenCapture() {
    liveVideoManager.stopWebcam();
    liveScreenManager.startCapture();
}

function cameraBtnClick() {
    startCameraCapture();
    console.log("cameraBtnClick");
}

function screenShareBtnClick() {
    startScreenCapture();
    console.log("screenShareBtnClick");
}

function newCameraSelected() {
    console.log("newCameraSelected ", cameraSelect.value);
    liveVideoManager.updateWebcamDevice(cameraSelect.value);
}

function newMicSelected() {
    console.log("newMicSelected", micSelect.value);
    liveAudioInputManager.updateMicrophoneDevice(micSelect.value);
}

function disconnectBtnClick() {
    setAppStatus("disconnected");
    geminiLiveApi.disconnect();
    stopAudioInput();
    
    // Clear PDF status
    pdfStatus.textContent = "";
    pdfStatus.className = "pdf-status";
}

function showDialogWithMessage(messageText) {
    const dialog = document.getElementById("dialog");
    const dialogMessage = document.getElementById("dialogMessage");
    dialogMessage.innerHTML = messageText;
    dialog.show();
}

async function getAvailableDevices(deviceType) {
    const allDevices = await navigator.mediaDevices.enumerateDevices();
    const devices = [];
    allDevices.forEach((device) => {
        if (device.kind === deviceType) {
            devices.push({
                id: device.deviceId,
                name: device.label || device.deviceId,
            });
        }
    });
    return devices;
}

async function getAvailableCameras() {
    return await this.getAvailableDevices("videoinput");
}

async function getAvailableAudioInputs() {
    return await this.getAvailableDevices("audioinput");
}

function setMaterialSelect(allOptions, selectElement) {
    allOptions.forEach((optionData) => {
        const option = document.createElement("md-select-option");
        option.value = optionData.id;

        const slotDiv = document.createElement("div");
        slotDiv.slot = "headline";
        slotDiv.innerHTML = optionData.name;
        option.appendChild(slotDiv);

        selectElement.appendChild(option);
    });
}

async function setAvailableCamerasOptions() {
    const cameras = await getAvailableCameras();
    const videoSelect = document.getElementById("cameraSource");
    setMaterialSelect(cameras, videoSelect);
}

async function setAvailableMicrophoneOptions() {
    const mics = await getAvailableAudioInputs();
    const audioSelect = document.getElementById("audioSource");
    setMaterialSelect(mics, audioSelect);
}

function setAppStatus(status) {
    disconnected.hidden = true;
    connecting.hidden = true;
    connected.hidden = true;
    speaking.hidden = true;

    switch (status) {
        case "disconnected":
            disconnected.hidden = false;
            break;
        case "connecting":
            connecting.hidden = false;
            break;
        case "connected":
            connected.hidden = false;
            break;
        case "speaking":
            speaking.hidden = false;
            break;
        default:
    }
}