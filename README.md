# KICK CLIPPER Worker (starter)

Serviço separado para processamento de vídeo. Destinado a transmissões/fontes de mídia
às quais você tenha acesso e autorização para capturar.

## Importante: o que esta versão faz e não faz

Esta é uma primeira implementação funcional de captura por FFmpeg e detecção simples
de possíveis destaques por pico de áudio. **Isso não é uma IA semântica**: ela não
entende se houve uma jogada incrível, piada ou reação. Um grito/volume alto pode ser
um falso positivo e um momento bom sem áudio alto pode passar despercebido.

Também não transforma um link de página `https://kick.com/canal` em vídeo. A API
pública da Kick pode fornecer dados do canal/live, mas o worker precisa receber uma
URL de mídia/HLS direta e autorizada. Não use métodos de extração que violem os
termos da plataforma ou direitos do streamer.

A composição webcam em cima + gameplay embaixo só é possível se a fonte recebida já
vier composta ou se forem fornecidas duas fontes separadas. Esta versão exporta a
fonte combinada em 9:16 por recorte/escala; não separa webcam de gameplay.

## Endpoints

- `GET /health`
- `POST /api/jobs`
- `GET /api/jobs`
- `GET /api/jobs/{job_id}`
- `POST /api/jobs/{job_id}/stop`

Exemplo de solicitação (com URL direta de mídia autorizada):

```json
{
  "stream_url": "https://seu-provedor-autorizado.example/live/index.m3u8",
  "duration_minutes": 30,
  "min_clip_seconds": 15,
  "max_clip_seconds": 60,
  "audio_peak_threshold_db": -18
}
```

A resposta inicial contém `job_id`. Consulte `GET /api/jobs/{job_id}` para acompanhar
status e lista de cortes.

## Implantação no Railway

1. Envie o conteúdo desta pasta para um repositório GitHub novo, por exemplo
   `KICK-CLIPPER-WORKER`.
2. No Railway, crie projeto a partir desse repositório.
3. O Railway detecta o `Dockerfile`.
4. Configure um Volume persistente montado em `/data` se quiser preservar MP4s
   entre reinicializações.
5. Configure `ALLOWED_ORIGINS` com o domínio real do frontend e/ou API que fará chamadas.
6. Implante e teste `GET /health`.

## Limitações operacionais

- A captura roda por uma janela finita de até 180 minutos por job.
- Os arquivos temporários TS são removidos ao terminar; os MP4s permanecem no volume.
- O estado dos jobs fica em memória e é perdido se o serviço reiniciar.
- Configure autenticação antes de expor publicamente este serviço. CORS não é autenticação.
- Não coloque tokens, cookies ou chaves secretas no frontend.
- Para uso real multiusuário, adicione fila persistente, autenticação, limites por usuário,
  limpeza/expiração de MP4s, monitoramento e armazenamento de objetos.
- A análise semântica de áudio/vídeo, transcrição, legendas sincronizadas, títulos e
  hashtags ainda precisam ser integrados como uma etapa posterior usando um modelo
  apropriado e credenciais protegidas no servidor.

## Integração com o site

O frontend deve chamar este worker diretamente para jobs de captura, ou o backend
principal deve encaminhar as solicitações. Não presuma que o endpoint atual do Render
já encaminha jobs para este serviço; isso precisa ser implementado.
