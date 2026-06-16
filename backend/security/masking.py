import re
from typing import Any

def mask_string(text: Any) -> str:
    """
    Masks sensitive information in a string.
    Casts non-string inputs to string first.
    """
    if not isinstance(text, str):
        text = str(text)
        
    # Mask Bearer tokens: Bearer eyJhbGci... -> Bearer ********
    text = re.sub(r'(Bearer\s+)[A-Za-z0-9_\-\.]+', r'\1********', text, flags=re.IGNORECASE)
    
    # Mask OpenRouter key pattern (sk-or-v1-...)
    text = re.sub(r'sk-or-v1-[a-zA-Z0-9]+', '********', text)
    
    # Mask sensitive keys with separators (=, :, etc.)
    # Supports optional quotes around keys (e.g. JSON {"password": "abc"})
    pattern = re.compile(
        r'(["\']?\b(?:app_key|app_secret|kis_app_key|kis_app_secret|account_no|account_password|token|access_token|refresh_token|secret|password|api_key|apikey)\b["\']?)(\s*[:=]\s*)(["\']?)([^\s"\',{}]+)\3',
        re.IGNORECASE
    )
    
    def replacer(match: re.Match) -> str:
        key = match.group(1)
        if (key.startswith('"') and key.endswith('"')) or (key.startswith("'") and key.endswith("'")):
            return f'{key}: "********"'
        else:
            clean_key = key.strip('"\'-')
            return f'{clean_key}: "********"'
            
    text = pattern.sub(replacer, text)
    
    # Mask account numbers with hyphen (8 digits - 2 digits) -> ********-**
    text = re.sub(r'\b\d{8}-\d{2}\b', '********-**', text)
    # Mask account numbers without hyphen (10 digits) -> **********
    text = re.sub(r'\b\d{10}\b', '**********', text)
    
    return text
