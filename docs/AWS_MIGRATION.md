# Moving to the AUreka AWS sandbox

The organiser's user manual sets the final-day constraints: one AWS account per team, **USD 100 total**,
**Mumbai (ap-south-1) only**, **no GPU instances** (t2/t3/t3a/t4g, m5/m6i/c5 large–xlarge only),
Bedrock on-demand allowed, IAM users/access keys blocked (use SSO + roles), secrets in Parameter Store
or Secrets Manager, and avoid NAT gateways, OpenSearch Serverless, EKS and idle endpoints.

Because GPUs are blocked, the open-weights models used during development are swapped for managed
equivalents. Only `.env` changes; the code paths already exist.

| Piece | Development | Sandbox |
|---|---|---|
| LLM | gpt-oss-20b (OpenAI-compatible API) | Bedrock `openai.gpt-oss-20b-1:0` (`LLM_PROVIDER=bedrock`) – same model, same prompts |
| STT | Whisper large-v3-turbo | Amazon Transcribe streaming, multi-language identification en-IN + hi-IN (`STT_PROVIDER=aws_transcribe`) |
| TTS | Kokoro-82M | Amazon Polly neural **Kajal** (bilingual Hindi / Indian English) (`TTS_PROVIDER=polly`) |
| App | laptop | one EC2 `t3.medium`/`t3.large` (or ECS Fargate) running the Docker image |
| DB | SQLite | SQLite on the instance's EBS volume (cheapest), or RDS `db.t4g.micro` Postgres |
| KB index | in-process BM25 | same (no OpenSearch) |

## Steps

1. `aws configure sso` (see the manual), `export AWS_PROFILE=team`.
2. Request Bedrock model access for gpt-oss-20b if the console asks for it (raise it with the organisers).
3. Build: `docker build --build-arg WITH_AWS=1 -t vaani .`
4. Launch an EC2 instance with an IAM role that allows `bedrock:InvokeModel`, `polly:SynthesizeSpeech`,
   `transcribe:StartStreamTranscription`. Tag it `Owner=<you>`, `Project=Team Vaani`.
5. Security group: open only 443 (or 8000 behind a reverse proxy) to the demo IPs. Browsers need HTTPS
   for microphone access on a non-localhost origin, so put Caddy/nginx with a certificate in front, or use
   an SSH tunnel / Session Manager port forwarding to `localhost`.
6. `.env` on the instance: `LLM_PROVIDER=bedrock`, `STT_PROVIDER=aws_transcribe`, `TTS_PROVIDER=polly`,
   `AWS_REGION=ap-south-1`, `ADMIN_KEY=<random>`.
7. Run `python -m bench.run_bench` and `python -m bench.audio_bench` on the instance and keep the outputs.
8. Stop the instance between sessions; delete everything with the cleanup checklist afterwards.

## Things to verify early (not tested here: no AWS access from this build environment)

- Transcribe streaming multi-language identification is enabled in ap-south-1 for en-IN + hi-IN.
  AWS documents mid-stream switching between English and Hindi; confirm the region and the en-IN pairing.
- Polly neural Kajal in ap-south-1 (the code asks for `LanguageCode` hi-IN or en-IN per sentence).
- gpt-oss-20b availability in ap-south-1 in your account, and whether Bedrock accepts the
  `reasoning_effort` field (the code retries without it).
- Turn latency on the sandbox: run a few calls and read `/dashboard` and the per-turn latency bars.

## Budget guardrails

- Keep LLM calls short: understanding uses `max_tokens=300`, KB answers `250`; there are no agent loops.
- The filler phrase is synthesised once per call and cached per language.
- Check spend twice a day in Budgets; set CloudWatch log retention to 3–7 days if you add log groups.
- Estimate cost from the AWS pricing pages for Transcribe (per second streamed), Polly (per character),
  Bedrock (per token) and the EC2 instance hours before the final day; this build does not include
  measured AWS costs.
