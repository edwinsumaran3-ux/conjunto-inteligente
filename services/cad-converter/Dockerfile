FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS build
ARG LIBREDWG_VERSION=0.14
ARG LIBREDWG_SHA256=cb6ee0b078c6d9e0f09d66f1feac33ba6342df88ae544e9f9335fab475218351
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential ca-certificates curl libpcre2-dev libxml2-dev pkg-config zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
RUN curl --fail --location --silent --show-error \
    "https://github.com/LibreDWG/libredwg/releases/download/${LIBREDWG_VERSION}/libredwg-${LIBREDWG_VERSION}.tar.gz" \
    --output /tmp/libredwg.tar.gz \
    && echo "${LIBREDWG_SHA256}  /tmp/libredwg.tar.gz" | sha256sum --check \
    && mkdir /tmp/source \
    && tar -xzf /tmp/libredwg.tar.gz -C /tmp/source \
    && cd "/tmp/source/libredwg-${LIBREDWG_VERSION}" \
    && ./configure --prefix=/usr/local CFLAGS="-O0 -g0" \
    && make -j2 \
    && make install

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpcre2-8-0 libxml2 zlib1g tesseract-ocr tesseract-ocr-spa \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /usr/share/licenses/libredwg /usr/share/src/libredwg
COPY --from=build /usr/local/bin/dwg2dxf /usr/local/bin/dwg2dxf
COPY --from=build /usr/local/lib/ /usr/local/lib/
COPY --from=build /tmp/source/libredwg-0.14/COPYING /usr/share/licenses/libredwg/COPYING
COPY --from=build /tmp/libredwg.tar.gz /usr/share/src/libredwg/libredwg-0.14.tar.gz
RUN ldconfig && useradd --system --uid 10002 --no-create-home --shell /usr/sbin/nologin cadworker
WORKDIR /app
COPY requirements.lock /app/requirements.lock
RUN python3 -m venv /opt/cad-converter \
    && /opt/cad-converter/bin/pip install --require-hashes --no-cache-dir --only-binary=:all: -r /app/requirements.lock
COPY server.py dxf_to_ifc.py dxf_to_bim_pro.py dxf_preflight.py sanitation_assessment.py conversion_review.py pdf_plan_reader.py /app/
COPY vendor/three-r128.min.js /app/vendor/three-r128.min.js
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENV HOME=/tmp
USER 10002
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=5 CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2)"
CMD ["/opt/cad-converter/bin/python", "/app/server.py"]
