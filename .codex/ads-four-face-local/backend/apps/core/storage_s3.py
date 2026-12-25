import os
import typing
import boto3
from botocore.client import Config
from botocore.signers import CloudFrontSigner
from urllib.parse import urljoin
import datetime
import hashlib
import base64

AWS_REGION = os.environ.get('AWS_S3_REGION_NAME', 'us-east-1')
AWS_S3_BUCKET = os.environ.get('AWS_STORAGE_BUCKET_NAME', '')
CF_KEY_PAIR_ID = os.environ.get('CLOUDFRONT_KEY_PAIR_ID', '')
CF_PRIVATE_KEY = os.environ.get('CLOUDFRONT_PRIVATE_KEY', '')  # PEM contents
USE_S3 = bool(AWS_S3_BUCKET)


def _s3_client():
    return boto3.client('s3', region_name=AWS_REGION, config=Config(signature_version='s3v4'))


def get_presigned_s3_url(key: str, expires: int = 3600, content_disposition: str | None = None, cache_control: str | None = None) -> str:
    """Generate a presigned S3 URL for private content."""
    if not USE_S3:
        # Fallback to local media URL
        return urljoin(os.environ.get('BASE_URL', 'http://localhost:8000'), f"/media/{key}")

    client = _s3_client()
    params = {'Bucket': AWS_S3_BUCKET, 'Key': key}
    if content_disposition:
        params['ResponseContentDisposition'] = content_disposition
    if cache_control:
        params['ResponseCacheControl'] = cache_control

    return client.generate_presigned_url('get_object', Params=params, ExpiresIn=expires)


def _rsa_signer(message):
    # CloudFront signer expects a signing function that returns a signature
    from cryptography.hazmat.primitives import serialization, hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    key = serialization.load_pem_private_key(CF_PRIVATE_KEY.encode('utf-8'), password=None)
    # CloudFront canned-policy signatures require RSA-SHA1.
    sig = key.sign(message, padding.PKCS1v15(), hashes.SHA1())  # nosec B303
    return sig


def get_cloudfront_signed_url(url: str, expires: int = 3600) -> str:
    """Create a signed CloudFront URL using key-pair.

    Requires `CLOUDFRONT_PRIVATE_KEY` (PEM) and `CLOUDFRONT_KEY_PAIR_ID` env vars.
    """
    if not CF_KEY_PAIR_ID or not CF_PRIVATE_KEY:
        return url

    def signer(message):
        return _rsa_signer(message)

    cf_signer = CloudFrontSigner(CF_KEY_PAIR_ID, signer)
    expire_time = datetime.datetime.utcnow() + datetime.timedelta(seconds=expires)
    return cf_signer.generate_presigned_url(url, date_less_than=expire_time)
