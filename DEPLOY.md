# Déploiement — VPS partagé

URL : **https://finnova.46.225.117.160.sslip.io** (basic auth, un compte par invité).

## Topologie

```
Internet ──► portfolio-caddy (:80/:443, TLS + basic auth)
                   │  réseau docker portfolio_portfolio_net
                   ▼
          finnova-review (console + API de revue, :8001)
                   │  réseau privé finnova_net
                   ▼
          finnova-api (API FinNova fournie, :8000)
```

- **Aucun port publié sur l'hôte.** Seul `finnova-review` rejoint le réseau de Caddy ;
  l'API FinNova n'est joignable que depuis le réseau privé.
- **Services préfixés `finnova-`**, pour ne pas entrer en collision avec les
  autres stacks du réseau partagé.
- **sslip.io** résout `finnova.46.225.117.160.sslip.io` vers l'IP du VPS : pas de
  DNS à configurer, Caddy obtient le certificat au premier appel.
- **Coût maîtrisé** : la clé OpenAI ne sert qu'aux PDF téléversés (les pièces
  fournies utilisent les transcriptions de référence), les extractions sont mises
  en cache par empreinte, et l'accès est limité aux comptes basic auth.

## Mise à jour

```bash
rsync -az --delete --exclude '.git/' --exclude '.venv/' --exclude '.env' \
  --exclude '.cache/' --exclude 'out/' --exclude 'volumes/' --exclude '__pycache__/' \
  ./ trader@46.225.117.160:~/finnova/
ssh trader@46.225.117.160 'cd ~/finnova && docker compose -f docker-compose.vps.yml up -d --build'
```

`.env` sur le VPS (chmod 600) : `OPENAI_API_KEY`, `OPENAI_MODEL=gpt-5.5`.

## Caddy

Bloc dans `~/portfolio/Caddyfile` (sauvegarder, **valider avant de recharger**) :

```caddyfile
finnova.46.225.117.160.sslip.io {
	encode gzip zstd
	# Demo privee : identifiants dans ~/finnova/.caddy-basicauth
	basic_auth {
		frederic <bcrypt-hash>
		sylvain <bcrypt-hash>
		raouf <bcrypt-hash>
	}
	reverse_proxy finnova-review:8001
}
```

```bash
docker exec portfolio-caddy caddy hash-password --plaintext '<mot de passe>'
docker exec portfolio-caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
docker exec portfolio-caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
```

## Exploitation

| Tâche | Commande (sur le VPS, dans `~/finnova`) |
| --- | --- |
| Logs | `docker logs -f finnova-review` |
| État | `docker compose -f docker-compose.vps.yml ps` |
| Vider le cache d'extraction | `rm -rf volumes/cache/*` |
| Arrêter | `docker compose -f docker-compose.vps.yml down` |
