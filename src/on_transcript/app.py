"""Transcribe completion placeholder until catalog extraction is built."""

def lambda_handler(event, context):
    """Accept transcription job notifications."""
    return {"status": "pending"}
