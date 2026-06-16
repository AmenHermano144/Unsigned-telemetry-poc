# view_poc

PoC  auditoría

---

## Estructura

`view_poc.py` es un único archivo, separado por capas con una responsabilidad clara cada una:

| Capa | Responsabilidad |
|---|---|
| Constantes y tablas | Endpoint, builds, modelos de device, regiones, OS por plataforma |
| `Device` (dataclass frozen) | Identidad sintética inmutable (did/iid/model/brand/UA/region) |
| `DevicePool` | Pool precalculado de N devices, entrega round-robin sin lock (`itertools.count`) |
| `Stats` | Contadores con `threading.Lock` para sent / failed / timeouts / errors |
| `ViewSender` | Construye el POST y dispara contra `/aweme/v1/aweme/stats`, con pool de `requests.Session` reusable |
| `resolve_video_id` | Aplana shortlinks de tiktok.com siguiendo redirects y extrae el id con regex |
| `run` | Orquestador: `ThreadPoolExecutor` de N workers + thread daemon reporter |
| `cli` | Entry point con `argparse` |

---

## Uso

```
pip install requests
python view_poc.py "https://www.tiktok.com/@user/video/72xxxxxxxxxxxxxxxxx" 5000
python view_poc.py 72xxxxxxxxxxxxxxxxx 5000 -w 800
```

Si pasás un shortlink (`vm.tiktok.com/...`) sigue redirects y extrae el id del path final.

---

## Por qué funciona

El endpoint `POST https://api19.tiktokv.com/aweme/v1/aweme/stats?...` es el telemetry sink de la app móvil de TikTok: la app lo llama cuando un video se reproduce, se comparte, etc. Es la ingestión cruda de views.

Lo que tiene de roto, punto por punto:

1. **Sin autenticación de usuario.** El endpoint no exige `sessionid` ni ningún token de cuenta. Cualquier cliente puede emitir el POST sin estar logueado en ninguna cuenta de TikTok.

2. **La identidad del request es client-supplied.** Los únicos identificadores que viajan son `device_id` e `iid` (install id). Son strings numéricos generados localmente por la app cuando se instala. Replicarlos es trivial: 19 dígitos random alcanzan, no hay challenge-response server-side que valide que el device realmente existe.

3. **Falta firma criptográfica en este path.** Los endpoints modernos de TikTok exigen headers firmados (`X-Gorgon`, `X-Khronos`, `X-Argus`, `X-Ladon`, `msToken`) calculados con claves embebidas en libs nativas (`libsscronet.so`, `libmetasec_ml.so`) que requieren reverse engineering serio para reproducir. El path legacy `/aweme/v1/aweme/stats` con builds viejos del cliente Trill (`version_code` 247–466, `aid=1180` = TikTok Lite/Trill) acepta requests sin esos headers o con una versión obsoleta del esquema de firma. Es un endpoint que sobrevivió al endurecimiento del resto de la API.

4. **El conteo se basa en un delta enviado por el cliente.** En el body va `play_delta=1` y el server lo suma directo al contador del video (`item_id`). No hay verificación de que el cliente haya pedido el manifest del video, haya hecho streaming real, ni que el delta sea plausible para la sesión.

5. **Throttling débil por device.** Como se puede mintear un device nuevo por request (o reutilizar uno de un pool de miles), cualquier rate-limit per-device se sortea trivialmente. El único choke real sería per-IP, y se evita con proxies; en este PoC ni siquiera hace falta para volúmenes moderados.

El "éxito" se detecta porque el server responde `200 OK` con un `Content-Type` que incluye `charset=utf-8`. Las respuestas de rate-limit o de device banneado cambian uno de los dos.

---

## Por qué es una vulnerabilidad fácil de usar

- **Superficie pública.** Vive en una API públicamente accesible (`api19.tiktokv.com`); no hace falta pivot interno ni credenciales robadas.
- **Sin secret material.** Para la versión legacy (`aid=1180`) no hay que extraer claves de un binario nativo ni implementar Gorgon/Ladon. El payload es solo form-encoded plano.
- **Sin estado entre requests.** Cada POST es independiente: no hay handshake, ni cookie, ni flow OAuth. Un `curl` con los headers correctos vale igual que cualquier worker del bot.
- **Costo por view ≈ 0.** Un thread pool modesto satura el ancho de banda local antes que el server empiece a tirar requests. El Go original con 3000 goroutines llega a miles de views/s desde un único host; el port en Python con 500 threads cae en el mismo orden de magnitud.
- **Reproducible.** El payload entero son ~15 parámetros conocidos. Toda la "lógica" de evasión consiste en variar device_id, build, modelo y UA dentro de tablas finitas.

### Impacto

- Infla métricas públicas (views, shares) → manipula el algoritmo de recomendación y el ranking de "trending".
- Distorsiona señales de monetización del creator fund.
- Habilita astroturfing, sabotaje competitivo (boostear contenido propio o de la competencia para hacer parecer artificial sus métricas), y boost artificial de campañas pagas.
- Corrompe analytics que terceros (marcas, agencias) compran como fuente de verdad de engagement.

### Mitigaciones esperables

- Migrar `/aweme/v1/aweme/stats` para que exija los headers firmados modernos (Gorgon/Khronos/Argus/Ladon + msToken), calculados con claves que roten y estén atadas a un install token emitido server-side.
- Ligar la ingestión de views a sesiones autenticadas o, mínimo, a un install token con TTL corto validado server-side antes de aceptar el delta.
- Anomaly detection per-IP / per-device fingerprint: distribución de UAs, builds y regiones por IP; velocidad de incremento por video; correlación temporal entre request del manifest y request del stat.
- Validación de plausibilidad del delta: que el `device_id` haya pedido el manifest del video antes, que el delta sea coherente con el tiempo desde el último request.

---

## Disclaimer

Este código existe exclusivamente para pruebas de seguridad sobre infraestructura.

No usar contra cuentas, videos o infraestructura ajena sin autorización. Inflar views en cuentas reales viola los TOS de TikTok y, según la jurisdicción, puede caer bajo leyes de fraude informático o competencia desleal.


