import logging
import smtplib
import sys
import dns.resolver
import base64
import time
from email.message import EmailMessage
import dkim
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import load_der_private_key
import os

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    stream=sys.stdout
)

logger = logging.getLogger('api_server')
env_mx_host = os.getenv('MX_HOST')
mx_port = int(os.getenv('MX_PORT', 25))

class EmailSender:
    @staticmethod
    def send_email(data):
        message = data['message']
        domain = data['domain']
        start_time = time.time()

        logger.info(f"Sending email from {message['from']} to {message['to']}")

        msg = EmailMessage()
        msg['From'] = message['from']
        msg['To'] = message['to']
        msg['Subject'] = message['subject']
        msg['List-Unsubscribe'] = f"<mailto:{message['from']}?subject=unsubscribe>"
        
        msg.set_content(message['body'])
        
        if message.get('html_body'):
            msg.add_alternative(message['html_body'], subtype='html')
        

        message_bytes = msg.as_bytes()
         
        dkimRecord = domain['dkimRecord']
        privateKey = dkimRecord['privateKey']
        selector = dkimRecord['selector']
        
        d = domain['domain']
        
        logger.info(f"DKIM signing domain: {d}")
    
        try:
            der_key_bytes = base64.b64decode(privateKey)
        except Exception as e:
            logger.error(f"Failed to decode base64 private key: {e}")
            logger.error(f"Private key format appears to be invalid")
            return {
                'success': False,
                'error': f"Failed to decode private key: {str(e)}",
                'metadata': {'dkimSigned': False}
            }
        
        # Load the DER key and convert to PEM
        try:
            private_key_obj = load_der_private_key(der_key_bytes, password=None)
            private_key_pem = private_key_obj.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption()
            )
            
            # Use the PEM-formatted key
            private_key_bytes = private_key_pem
             
            sig = dkim.sign(
                message_bytes,
                selector.encode(),
                d.encode(),
                private_key_bytes,
                canonicalize=(b'relaxed', b'relaxed')
            )

            # Create new message with the signature
            # The signature might contain newlines that need to be stripped
            sig_header = sig.decode('utf-8').replace('\n', '').replace('\r', '')
            
            # Extract just the signature value (remove "DKIM-Signature: " prefix if present)
            if sig_header.startswith('DKIM-Signature: '):
                sig_header = sig_header[16:]  # Remove "DKIM-Signature: " prefix
            
            # Create new message and add headers in the correct order
            new_msg = EmailMessage()
            new_msg.add_header("DKIM-Signature", sig_header)
            new_msg['From'] = message['from']
            new_msg['To'] = message['to']
            new_msg['Subject'] = message['subject']
            new_msg['List-Unsubscribe'] = f"<mailto:{message['from']}?subject=unsubscribe>"
            
            if message.get('html_body'):
                new_msg.set_content(message['body'])
                new_msg.add_alternative(message['html_body'], subtype='html')
            else:
                new_msg.set_content(message['body'])
                
            msg = new_msg
            dkim_signed = True
        except Exception as e:
            logger.error(f"Failed to sign email with DKIM: {e}")
            dkim_signed = False

        recipient_domain = message['to'].split('@')[-1]

        to_address = message['to']
        
        try:
            try:
                mx_records = sorted(dns.resolver.resolve(recipient_domain, 'MX'), key=lambda x: x.preference)
            except Exception as dns_error:
                logger.warning(f"Failed to resolve MX records for {recipient_domain}: {dns_error}")
                mx_records = []

            for mx in mx_records:
                mx_host = str(mx.exchange).rstrip('.') if env_mx_host is None else env_mx_host
                logger.info(f"Attempting to deliver to MX server: {mx_host}:{mx_port}")
                
                try:
                    with smtplib.SMTP(mx_host, mx_port, timeout=30) as server:
                        server.ehlo()                        
                        try:
                            server.starttls()
                            server.ehlo()
                        except smtplib.SMTPException as e:
                            logger.warning(f"TLS not available on {mx_host}: {e}")
                        
                        server.send_message(msg)
                        delivery_time = time.time() - start_time
                        logger.info(f"Email delivered to {to_address} via {mx_host}")
                        return {
                            'success': True,
                            'metadata': {
                                'mxServer': mx_host,
                                'deliveryTime': round(delivery_time, 3),
                                'dkimSigned': dkim_signed
                            }
                        }
                except Exception as e:
                    logger.warning(f"Failed to deliver to {mx_host}: {e}")
                    continue
        
                
        except Exception as e:
            delivery_time = time.time() - start_time
            logger.error(f"Failed to send email: {e}")
            return {
                'success': False,
                'error': str(e),
                'metadata': {
                    'deliveryTime': round(delivery_time, 3),
                    'dkimSigned': dkim_signed
                }
            }
 