import os
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.jaeger.thrift import JaegerExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.django import DjangoInstrumentor
from opentelemetry.instrumentation.psycopg2 import Psycopg2Instrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.instrumentation.celery import CeleryInstrumentor


def configure_opentelemetry():
    service_name = os.environ.get('OTEL_SERVICE_NAME', 'incite-backend')
    resource = Resource.create({"service.name": service_name})

    provider = TracerProvider(resource=resource)
    trace.set_tracer_provider(provider)

    # Configure exporters based on environment
    jaeger_url = os.environ.get('JAEGER_AGENT_HOST')
    otlp_endpoint = os.environ.get('OTLP_ENDPOINT')

    if jaeger_url:
        jaeger_exporter = JaegerExporter(agent_host_name=jaeger_url, agent_port=int(os.environ.get('JAEGER_AGENT_PORT', 6831)))
        provider.add_span_processor(BatchSpanProcessor(jaeger_exporter))

    if otlp_endpoint:
        otlp_exporter = OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True)
        provider.add_span_processor(BatchSpanProcessor(otlp_exporter))

    # Auto-instrument common libraries
    try:
        DjangoInstrumentor().instrument()
        Psycopg2Instrumentor().instrument()
        RedisInstrumentor().instrument()
        RequestsInstrumentor().instrument()
        CeleryInstrumentor().instrument()
    except Exception:
        pass


configure_opentelemetry()
