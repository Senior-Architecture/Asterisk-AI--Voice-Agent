import asyncio
import base64
import json
import logging
import os
import subprocess
import tempfile
import wave
from typing import Optional

from websockets.server import serve
from vosk import Model as VoskModel, KaldiRecognizer
from llama_cpp import Llama
from piper import PiperVoice

logging.basicConfig(level=logging.INFO)

class AudioProcessor:
    """Handles audio format conversions for MVP uLaw 8kHz pipeline"""
    
    @staticmethod
    def resample_audio(input_data: bytes, input_rate: int, output_rate: int, 
                      input_format: str = "raw", output_format: str = "raw") -> bytes:
        """Resample audio using sox"""
        try:
            with tempfile.NamedTemporaryFile(suffix=f".{input_format}", delete=False) as input_file:
                input_file.write(input_data)
                input_path = input_file.name
            
            with tempfile.NamedTemporaryFile(suffix=f".{output_format}", delete=False) as output_file:
                output_path = output_file.name
            
            # Use sox to resample - specify input format for raw PCM data
            cmd = [
                'sox',
                '-t', 'raw',  # input format: raw
                '-r', str(input_rate),  # input sample rate
                '-e', 'signed-integer',  # input encoding
                '-b', '16',  # input bit depth
                '-c', '1',  # input channels
                input_path,
                '-r', str(output_rate),  # output sample rate
                '-c', '1',  # mono
                '-e', 'signed-integer',
                '-b', '16',
                output_path
            ]
            
            result = subprocess.run(cmd, capture_output=True, check=True)
            
            with open(output_path, 'rb') as f:
                resampled_data = f.read()
            
            # Cleanup
            os.unlink(input_path)
            os.unlink(output_path)
            
            return resampled_data
            
        except Exception as e:
            logging.error(f"Audio resampling failed: {e}")
            return input_data
    
    @staticmethod
    def convert_to_ulaw_8k(input_data: bytes, input_rate: int) -> bytes:
        """Convert audio to uLaw 8kHz format for ARI playback"""
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as input_file:
                input_file.write(input_data)
                input_path = input_file.name
            
            with tempfile.NamedTemporaryFile(suffix=".ulaw", delete=False) as output_file:
                output_path = output_file.name
            
            # Use sox to convert to uLaw 8kHz
            cmd = [
                'sox',
                input_path,
                '-r', '8000',  # 8kHz
                '-c', '1',      # mono
                '-e', 'mu-law', # uLaw encoding
                '-t', 'raw',    # raw format
                output_path
            ]
            
            result = subprocess.run(cmd, capture_output=True, check=True)
            
            with open(output_path, 'rb') as f:
                ulaw_data = f.read()
            
            # Cleanup
            os.unlink(input_path)
            os.unlink(output_path)
            
            return ulaw_data
            
        except Exception as e:
            logging.error(f"uLaw conversion failed: {e}")
            return input_data

class LocalAIServer:
    def __init__(self):
        self.stt_model: Optional[VoskModel] = None
        self.llm_model: Optional[Llama] = None
        self.tts_model: Optional[PiperVoice] = None
        self.audio_processor = AudioProcessor()
        
        # Model paths
        self.stt_model_path = "/app/models/stt/vosk-model-small-en-us-0.15"
        self.llm_model_path = "/app/models/llm/TinyLlama-1.1B-Chat-v1.0.Q4_K_M.gguf"
        self.tts_model_path = "/app/models/tts/en_US-lessac-medium.onnx"

    async def initialize_models(self):
        """Initialize all AI models with proper error handling"""
        logging.info("🚀 Initializing enhanced AI models for MVP...")
        
        # Initialize STT model
        await self._load_stt_model()
        
        # Initialize LLM model
        await self._load_llm_model()
        
        # Initialize TTS model
        await self._load_tts_model()
        
        logging.info("✅ All models loaded successfully for MVP pipeline")

    async def _load_stt_model(self):
        """Load STT model with 16kHz support"""
        try:
            if not os.path.exists(self.stt_model_path):
                raise FileNotFoundError(f"STT model not found at {self.stt_model_path}")
            
            self.stt_model = VoskModel(self.stt_model_path)
            logging.info(f"✅ STT model loaded: {self.stt_model_path} (16kHz native)")
        except Exception as e:
            logging.error(f"❌ Failed to load STT model: {e}")
            raise

    async def _load_llm_model(self):
        """Load LLM model"""
        try:
            if not os.path.exists(self.llm_model_path):
                raise FileNotFoundError(f"LLM model not found at {self.llm_model_path}")
            
            self.llm_model = Llama(model_path=self.llm_model_path, n_ctx=2048)
            logging.info(f"✅ LLM model loaded: {self.llm_model_path}")
        except Exception as e:
            logging.error(f"❌ Failed to load LLM model: {e}")
            raise

    async def _load_tts_model(self):
        """Load TTS model (Piper) with 22kHz support"""
        try:
            if not os.path.exists(self.tts_model_path):
                raise FileNotFoundError(f"TTS model not found at {self.tts_model_path}")
            
            self.tts_model = PiperVoice.load(self.tts_model_path)
            logging.info(f"✅ TTS model loaded: {self.tts_model_path} (22kHz native)")
        except Exception as e:
            logging.error(f"❌ Failed to load TTS model: {e}")
            raise

    async def reload_models(self):
        """Hot reload all models without restarting the server"""
        logging.info("🔄 Hot reloading models...")
        try:
            await self.initialize_models()
            logging.info("✅ Models reloaded successfully")
        except Exception as e:
            logging.error(f"❌ Model reload failed: {e}")
            raise

    async def process_stt(self, audio_data: bytes) -> str:
        """Process STT with 8kHz to 16kHz resampling for Vosk compatibility"""
        try:
            if not self.stt_model:
                logging.error("STT model not loaded")
                return ""
            
            # Resample 8kHz AudioSocket input to 16kHz for Vosk
            logging.debug(f"🎵 STT INPUT - Resampling 8kHz → 16kHz: {len(audio_data)} bytes")
            resampled_audio = self.audio_processor.resample_audio(
                audio_data, 8000, 16000, "raw", "raw"
            )
            logging.debug(f"🎵 STT RESAMPLED - Resampled audio: {len(resampled_audio)} bytes")
            
            # Process with Vosk at 16kHz
            recognizer = KaldiRecognizer(self.stt_model, 16000)
            
            # Check if recognizer accepts the waveform
            if recognizer.AcceptWaveform(resampled_audio):
                result = json.loads(recognizer.Result())
                logging.debug(f"🎵 STT INTERMEDIATE - Partial result: {result}")
            else:
                result = json.loads(recognizer.FinalResult())
                logging.debug(f"🎵 STT FINAL - Final result: {result}")
            
            transcript = result.get("text", "").strip()
            logging.info(f"📝 STT RESULT - Transcript: '{transcript}' (length: {len(transcript)})")
            return transcript
            
        except Exception as e:
            logging.error(f"STT processing failed: {e}", exc_info=True)
            return ""

    async def process_llm(self, text: str) -> str:
        """Process LLM with enhanced prompting"""
        try:
            if not self.llm_model:
                logging.warning("LLM model not loaded, using fallback")
                return "I'm here to help you. How can I assist you today?"
            
            # Enhanced prompt for better responses
            prompt = f"""You are a helpful AI voice assistant. Respond naturally and conversationally to the user's input.

User: {text}

Assistant:"""
            
            output = self.llm_model(
                prompt, 
                max_tokens=100, 
                stop=["User:", "\n\n"], 
                echo=False,
                temperature=0.7
            )
            
            response = output['choices'][0]['text'].strip()
            logging.info(f"🤖 LLM RESULT - Response: '{response}'")
            return response
            
        except Exception as e:
            logging.error(f"LLM processing failed: {e}", exc_info=True)
            return "I'm here to help you. How can I assist you today?"

    async def process_tts(self, text: str) -> bytes:
        """Process TTS with 8kHz uLaw generation directly"""
        try:
            if not self.tts_model:
                logging.error("TTS model not loaded")
                return b""
            
            # Generate WAV at 8kHz using Piper (native rate for telephony)
            logging.debug(f"🔊 TTS INPUT - Generating 8kHz audio for: '{text}'")
            
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as wav_file:
                wav_path = wav_file.name
            
            # Synthesize with Piper at 8kHz - collect generator output
            with wave.open(wav_path, "wb") as wav_file:
                wav_file.setnchannels(1)  # Mono
                wav_file.setsampwidth(2)  # 16-bit
                wav_file.setframerate(8000)  # 8kHz for telephony
                
                # Piper.synthesize returns AudioChunk objects, collect all chunks
                audio_generator = self.tts_model.synthesize(text)
                for audio_chunk in audio_generator:
                    wav_file.writeframes(audio_chunk.audio_int16_bytes)
            
            # Read the generated WAV
            with open(wav_path, 'rb') as f:
                wav_data = f.read()
            
            # Convert to uLaw 8kHz for ARI playback (minimal conversion)
            logging.debug(f"🔄 TTS CONVERSION - Converting 8kHz WAV → 8kHz uLaw")
            ulaw_data = self.audio_processor.convert_to_ulaw_8k(wav_data, 8000)
            
            # Cleanup
            os.unlink(wav_path)
            
            logging.info(f"🔊 TTS RESULT - Generated uLaw 8kHz audio: {len(ulaw_data)} bytes")
            return ulaw_data
            
        except Exception as e:
            logging.error(f"TTS processing failed: {e}", exc_info=True)
            return b""

    async def handler(self, websocket):
        """Enhanced WebSocket handler with MVP pipeline and hot reloading"""
        logging.info(f"🔌 New connection established: {websocket.remote_address}")
        try:
            async for message in websocket:
                if isinstance(message, bytes):
                    # Binary audio data from AudioSocket
                    logging.info(f"🎵 AUDIO INPUT - Received audio: {len(message)} bytes")
                    
                    # Full MVP pipeline: STT → LLM → TTS
                    transcript = await self.process_stt(message)
                    
                    if transcript.strip():
                        llm_response = await self.process_llm(transcript)
                        
                        if llm_response.strip():
                            audio_response = await self.process_tts(llm_response)
                            
                            if audio_response:
                                await websocket.send(audio_response)
                                logging.info("📤 AUDIO OUTPUT - Sent uLaw 8kHz response")
                            else:
                                logging.warning("🔊 TTS - No audio generated")
                        else:
                            logging.info("🤖 LLM - Empty response, skipping TTS")
                    else:
                        logging.info("📝 STT - No speech detected, skipping pipeline")
                
                else:
                    # JSON messages
                    try:
                        data = json.loads(message)
                        
                        if data.get("type") == "tts_request":
                            # Direct TTS request
                            tts_text = data.get("text", "")
                            call_id = data.get("call_id", "unknown")
                            logging.info(f"🔊 TTS REQUEST - Call {call_id}: '{tts_text}'")
                            
                            audio_response = await self.process_tts(tts_text)
                            
                            response = {
                                "type": "tts_response",
                                "text": tts_text,
                                "audio_data": base64.b64encode(audio_response).decode('utf-8'),
                                "call_id": call_id
                            }
                            await websocket.send(json.dumps(response))
                            logging.info(f"📤 TTS RESPONSE - Sent {len(audio_response)} bytes")
                        
                        elif data.get("type") == "audio":
                            # Audio data from AI Engine (legacy format)
                            audio_data = base64.b64decode(data.get("data", ""))
                            logging.info(f"🎵 AUDIO INPUT - Received audio: {len(audio_data)} bytes")
                            
                            # Full MVP pipeline: STT → LLM → TTS
                            transcript = await self.process_stt(audio_data)
                            
                            if transcript.strip():
                                llm_response = await self.process_llm(transcript)
                                
                                if llm_response.strip():
                                    audio_response = await self.process_tts(llm_response)
                                    
                                    if audio_response:
                                        await websocket.send(audio_response)
                                        logging.info("📤 AUDIO OUTPUT - Sent uLaw 8kHz response")
                                    else:
                                        logging.warning("🔊 TTS - No audio generated")
                                else:
                                    logging.info("🤖 LLM - Empty response, skipping TTS")
                            else:
                                logging.info("📝 STT - No speech detected, skipping pipeline")
                        
                        elif data.get("type") == "reload_models":
                            # Hot reload models
                            logging.info("🔄 RELOAD REQUEST - Hot reloading models...")
                            await self.reload_models()
                            
                            response = {
                                "type": "reload_response",
                                "status": "success",
                                "message": "Models reloaded successfully"
                            }
                            await websocket.send(json.dumps(response))
                            logging.info("✅ RELOAD COMPLETE - Models reloaded")
                        
                        else:
                            logging.warning(f"❓ Unknown message type: {data.get('type')}")
                    
                    except json.JSONDecodeError:
                        logging.warning(f"❓ Invalid JSON message: {message}")
        
        except Exception as e:
            logging.error(f"❌ WebSocket handler error: {e}", exc_info=True)
        finally:
            logging.info(f"🔌 Connection closed: {websocket.remote_address}")

async def main():
    """Main server function"""
    server = LocalAIServer()
    await server.initialize_models()
    
    async with serve(server.handler, "0.0.0.0", 8765):
        logging.info("🚀 Enhanced Local AI Server started on ws://0.0.0.0:8765")
        logging.info("📋 MVP Pipeline: AudioSocket (8kHz) → STT (16kHz) → LLM → TTS (8kHz uLaw) - Optimized!")
        logging.info("🔄 Hot Reload: Send {'type': 'reload_models'} to reload models")
        await asyncio.Future()  # Run forever

if __name__ == "__main__":
    asyncio.run(main())
