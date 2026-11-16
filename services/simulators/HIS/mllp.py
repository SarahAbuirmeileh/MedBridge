import socket
from config import MEDBRIDGE_HOST, MEDBRIDGE_PORT

# -------------------------------------------------
# MLLP

SB, EB, CR = b"\x0b", b"\x1c", b"\r"

def send_mllp(message: str, timeout: float = 5.0) -> str:
    """Send one HL7 message framed with MLLP"""
    print(f"Sending to MedBridge ({MEDBRIDGE_HOST}:{MEDBRIDGE_PORT})\n{message.replace(chr(13), chr(10))}")
    with socket.create_connection(
        (MEDBRIDGE_HOST, MEDBRIDGE_PORT), 
        timeout=timeout) as client:
        
        client.sendall(SB + message.encode("utf-8") + EB + CR)
        
        # To guarantee that we receive the entire response
        # TCP is a stream-oriented protocol, meaning that data can be received in chunks of bytes
        
        response = b"" # b -> bytes
        while not response.endswith(EB + CR):
            # 4096 the maximum amount of data to be received at once (buffer size)
            chunk = client.recv(4096)
            if not chunk:
                break
            response += chunk

    # strip() ->  HL7 message framing characters
    # decode() -> convert bytes to string using utf-8 encoding, and replace any invalid characters with a replacement character
    return response.strip(SB + EB + CR).decode("utf-8", "replace")
