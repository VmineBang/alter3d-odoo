# Alter 3D Print ERP — Guide de Maintenance, Mises à Jour, IA Réelle & Audit Qualité

Ce guide explique comment faire évoluer l'ERP Alter 3D Print (`alter3dprint.com`) après la mise en production sans perdre de données clients, factures ou stock, et comment brancher un modèle IA réel ou ElevenLabs tout en protégeant les informations sensibles de l'atelier (Loi 18-07).

---

## 1. Cycle de Mise à Jour et Maintenance (Sans Risque)

Règle d'or : **on ne modifie jamais la base de production en direct.** Chaque correction de bug ou nouvelle fonction suit ces 7 étapes :

1. **Branche isolée Git**
   - Créer une branche dédiée (`git checkout -b fix/nom-du-bug` ou `feat/nom-fonction`).
   - Ne jamais mélanger deux gros changements dans le même commit.
2. **Tests locaux complets sur base jetable (`alter3d_test`)**
   - Exécuter :
     ```powershell
     powershell -ExecutionPolicy Bypass -File scripts/check-source.ps1
     powershell -ExecutionPolicy Bypass -File scripts/test-odoo.ps1
     ```
   - Exigence : `0 failed, 0 error(s), 0 skipped` à l'installation (`-i`) et à la mise à jour (`-u`).
3. **Revue de sécurité indépendante (non-auteur)**
   - Avant tout déploiement, exécuter une revue indépendante couvrant qualité logique, RBAC, isolation multi-sociétés, SSRF, SQL/XSS et sécurité des connecteurs externes, puis valider sur un tag de release dédié.
4. **Sauvegarde chiffrée de production : dossier réservé à l'opérateur, copie externalisée obligatoire (`backup-split-online.ps1`, `RC16-L2`, `F3`)**
   - La clé de chiffrement, la configuration `rclone` (qui contient le jeton Drive) et les anciennes clés vivent dans `~/alter3d-backup/`, hors du projet et hors de tout dossier monté dans Odoo (`secrets/` y est monté). Une seule fois, sur le VPS, depuis le compte de déploiement :
     ```bash
     # Dossier de sauvegarde réservé à l'opérateur : créer la clé (refuse d'écraser une clé existante)
     test "$(id -u)" -ne 0 && \
     install -d -m 700 "$HOME/alter3d-backup" "$HOME/alter3d-backup/key_archive" && \
     test ! -e "$HOME/alter3d-backup/gdrive_backup.key" && \
     ( umask 077 && openssl rand -hex 32 > "$HOME/alter3d-backup/gdrive_backup.key" ) && \
     echo "BACKUP_KEY_CREATED"
     ```
     Copier immédiatement la clé dans le gestionnaire de mots de passe du Gérant (copie hors serveur) : sans elle, les sauvegardes distantes sont illisibles. Créer ensuite le remote `alter3d_gdrive` (Google Drive, portée `drive.file`) ; sur un serveur sans navigateur, répondre « non » à la configuration automatique et lancer `rclone authorize` sur le PC :
     ```bash
     ( umask 077 && rclone config --config "$HOME/alter3d-backup/rclone.conf" )
     ```
   - Sauvegarde complète PostgreSQL + filestore, copie chiffrée AES-256-GCM vérifiée sur le remote, avant chaque mise à jour :
     ```bash
     # Sauvegarde de production (copie externalisée obligatoire) — sur Windows : powershell -File ... avec les mêmes paramètres
     pwsh -File scripts/backup-split-online.ps1 \
       -ComposeFilePath compose.prod.yaml \
       -ServiceName odoo-prod \
       -TargetDb alter3d_prod \
       -FilestoreVolume alter3d_odoo_prod_filestore \
       -IncludeNightlyMedia \
       -KeyPath "$HOME/alter3d-backup/gdrive_backup.key" \
       -KeyArchiveDir "$HOME/alter3d-backup/key_archive" \
       -RcloneConfigPath "$HOME/alter3d-backup/rclone.conf"
     ```
   - La commande écrit sur l'hôte `runtime/backups/alter3d_prod_online_<Horodatage>.dump` et `runtime/backups/alter3d_prod_media_2am_<Horodatage>.tar.gz` (ainsi que leurs empreintes locales `.sha256`, dans un dossier limité à l'opérateur) sans arrêter `odoo-prod`, puis envoie les versions chiffrées.
   - **Réussite** : code de sortie `0`, `Google Drive Offsite    : uploaded_verified`, `Nightly Media Offsite   : uploaded_verified` et `Result                  : PASS`. **Échec** (clé absente ou placée dans un dossier monté dans Odoo, fichier lisible par d'autres comptes, configuration `rclone` ou remote absent, envoi ou vérification en erreur) : code de sortie non nul et `Result                  : FAIL` dans `runtime/logs/backup-split-online.log` ; la copie locale est conservée. Seule l'option explicite `-SkipOffsite` produit une sauvegarde locale seule (`PASS (local only: -SkipOffsite)`).
   - Planification (adapter `User=`, `WorkingDirectory=` et les deux lignes `Environment=` avec `sudo systemctl edit` si besoin ; la minuterie horaire saute `02:05` et partage le verrou `/run/lock/alter3d-backup.lock` avec la sauvegarde nocturne) ; la première ligne `start` doit réussir avant d'activer les minuteries :
     ```bash
     # Minuteries systemd et alerte locale des sauvegardes de production
     cd /srv/alter3d_odoo && \
     sudo cp config/systemd/alter3d-backup-alert@.service config/systemd/alter3d-backup-hourly.service config/systemd/alter3d-backup-hourly.timer config/systemd/alter3d-backup-nightly.service config/systemd/alter3d-backup-nightly.timer /etc/systemd/system/ && \
     sudo systemctl daemon-reload && \
     sudo systemctl start alter3d-backup-nightly.service && \
     sudo systemctl enable --now alter3d-backup-hourly.timer alter3d-backup-nightly.timer && \
     echo "BACKUP_TIMERS_ENABLED"
     ```
     Un échec laisse l'unité en état `failed` et déclenche `OnFailure=alter3d-backup-alert@%n.service`, qui écrit une alerte locale critique dans `journald` (`journalctl -t alter3d-backup-alert`) et dans `/var/log/alter3d-backup-alerts.log` (sans appel réseau ni e-mail externe). En complément dans Odoo, l'action planifiée horaire `cron_run_hourly_backup_health_watchdog` vérifie que `online_db_pgdump` (`<= 2 h`) et `nightly_media_2am` (`<= 26 h`) sont tous deux chiffrés et `uploaded_verified`.
5. **Mise à jour Odoo sans perte de données (`-u`)**
   - En **développement / test** (`compose.yaml`, services `odoo-dev` et `odoo-test`) :
     ```bash
     docker compose exec -T odoo-dev odoo -c /etc/odoo/odoo.conf -d alter3d_dev -u "<module_modifie>" --stop-after-init
     docker compose restart odoo-dev
     ```
   - En **production** (`compose.prod.yaml`, service `odoo-prod`) :
     ```bash
     docker compose -f compose.prod.yaml exec -T odoo-prod odoo -c /etc/odoo/odoo.conf -d alter3d_prod -u "<module_modifie>" --stop-after-init
     docker compose -f compose.prod.yaml restart odoo-prod
     ```
   - Si un champ existant change de type ou de structure, écrire un script de migration versionné `migrations/19.0.x.y.z/post-migrate.py` (testé d'abord sur une copie de la base).
6. **Plan de retour arrière (Rollback en moins de 3 minutes avec images en cache — `SEC-R10 L2`, `SEC-R11 NEW-L2`, `SEC-R12 L1`, `SEC-R13 N1/N2`, `SEC-R14 N2` & `F4`)**
   - Toutes les images Docker (`postgres:16`, `odoo:19.0`, `evoapicloud/evolution-api:v2.2.3`) sont verrouillées par empreinte `@sha256` dans `compose.prod.yaml` et `compose.yaml`, et imprimées dans chaque journal de test.
   - **Règle de sécurité avant toute suppression** : le conteneur `postgres` de `compose.prod.yaml` ne monte pas `/backups`. Exécuter d'abord le **bloc 1** ci-dessous (chaîné par `&&` pour stopper immédiatement à la moindre erreur sans fermer la session SSH ni perdre `errexit` dans un sous-shell) afin de vérifier les empreintes `.sha256`, copier le dump dans le conteneur, valider sa table des matières (`pg_restore -l`), contrôler l'archive filestore (`tar -tzf`) et créer le marqueur `/tmp/alter3d_restore.verified` **avant** d'arrêter `odoo-prod`, d'exécuter `DROP DATABASE` ou de vider le filestore :
     ```bash
     # Bloc 1 — Vérification préalable obligatoire (sans aucun arrêt ni suppression)
     DUMP_FILE="alter3d_prod_online_<Horodatage>.dump" && \
     MEDIA_TAR="alter3d_prod_media_2am_<Horodatage>.tar.gz" && \
     docker compose -f compose.prod.yaml exec -T postgres rm -f /tmp/alter3d_restore.verified && \
     ( cd runtime/backups && sha256sum -c "${DUMP_FILE}.sha256" && { [ ! -f "${MEDIA_TAR}.sha256" ] || sha256sum -c "${MEDIA_TAR}.sha256"; } ) && \
     docker compose -f compose.prod.yaml cp "runtime/backups/${DUMP_FILE}" postgres:/tmp/alter3d_restore.dump && \
     docker compose -f compose.prod.yaml exec -T postgres pg_restore -l /tmp/alter3d_restore.dump > /dev/null && \
     docker run --rm -v "$(pwd)/runtime/backups:/backups:ro" postgres:16@sha256:3950ad7c3148ca2175ef1b6c36c9efbf78957ae8fbe8b3a5d7c35af50500382f tar -tzf "/backups/${MEDIA_TAR}" > /dev/null && \
     docker compose -f compose.prod.yaml exec -T postgres touch /tmp/alter3d_restore.verified && \
     echo "PRE_DROP_CHECKS_OK"
     ```
   - **Arrêter immédiatement si le bloc 1 affiche une erreur** — le bloc 2 vérifie d'entrée la présence de `/tmp/alter3d_restore.verified` et refuse de continuer si le bloc 1 n'a pas réussi. Conserver impérativement **`OWNER alter3d_odoo`** et **`--no-owner --role=alter3d_odoo --exit-on-error`** (ne **jamais** passer `--role=alter3d_pg_admin`, sinon Odoo connecté en `NOSUPERUSER` `alter3d_odoo` recevra `permission denied for table`). Par défaut, le bloc 2 purge aussi `/target_fs/sessions` et applique la quarantaine post-restauration (`action_apply_company_post_restore_quarantine` sur toutes les sociétés) avant de redémarrer `odoo-prod`, afin qu'aucun message WhatsApp, colis, appel IA, post social ou événement pixel antérieur au rollback ne reparte automatiquement (ne passer `SKIP_POST_RESTORE_QUARANTINE=1` que lors d'une bascule live explicitement validée par le Gérant) :
     ```bash
     # Bloc 2 — Retour au tag précédent, restauration M1 + filestore, quarantaine sortante et recréation des conteneurs
     # Droits : un tag sans groupe dédié est refusé avant tout arrêt, le fichier temporaire est nettoyé et la copie revient
     # à la branche ou au commit de départ (ROLLBACK_REFUSED_CHECKOUT_RESTORED). Sur CHECKOUT_RESTORE_FAILED, lancer
     # le « git checkout » affiché avant toute autre opération : les minuteries de sauvegarde utilisent cette copie.
     MEDIA_TAR="alter3d_prod_media_2am_<Horodatage>.tar.gz" && \
     docker compose -f compose.prod.yaml exec -T postgres test -f /tmp/alter3d_restore.verified && \
     PERMISSIONS_CHECK="$(mktemp)" && cp scripts/check-prod-permissions.sh "$PERMISSIONS_CHECK" && \
     START_REF="$(git branch --show-current)" && START_REF="${START_REF:-$(git rev-parse --verify HEAD)}" && \
     git checkout "release-candidate-<precedent>" && \
     { bash "$PERMISSIONS_CHECK" || {
         rm -f "$PERMISSIONS_CHECK"
         if git checkout "$START_REF"; then echo "ROLLBACK_REFUSED_CHECKOUT_RESTORED $START_REF"
         else echo "CHECKOUT_RESTORE_FAILED : lancer « git checkout $START_REF » avant toute autre commande"
         fi
         false
     }; } && \
     docker compose -f compose.prod.yaml stop odoo-prod && \
     docker compose -f compose.prod.yaml exec -T postgres psql -U alter3d_pg_admin -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS alter3d_prod;" && \
     docker compose -f compose.prod.yaml exec -T postgres psql -U alter3d_pg_admin -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE alter3d_prod OWNER alter3d_odoo;" && \
     docker compose -f compose.prod.yaml exec -T postgres psql -U alter3d_pg_admin -d postgres -v ON_ERROR_STOP=1 -c "REVOKE ALL ON DATABASE alter3d_prod FROM PUBLIC, alter3d_evolution; GRANT CONNECT, TEMPORARY ON DATABASE alter3d_prod TO alter3d_odoo;" && \
     docker compose -f compose.prod.yaml exec -T postgres pg_restore -U alter3d_pg_admin -d alter3d_prod --no-owner --role=alter3d_odoo --exit-on-error /tmp/alter3d_restore.dump && \
     docker compose -f compose.prod.yaml exec -T postgres rm -f /tmp/alter3d_restore.dump /tmp/alter3d_restore.verified && \
     docker run --rm -v alter3d_odoo_prod_filestore:/target_fs -v "$(pwd)/runtime/backups:/backups:ro" postgres:16@sha256:3950ad7c3148ca2175ef1b6c36c9efbf78957ae8fbe8b3a5d7c35af50500382f sh -c "tar -tzf /backups/${MEDIA_TAR} > /dev/null && rm -rf /target_fs/filestore/alter3d_prod /target_fs/sessions && tar -xzf /backups/${MEDIA_TAR} -C /target_fs && rm -rf /target_fs/sessions" && \
     if [ "${SKIP_POST_RESTORE_QUARANTINE:-0}" != "1" ]; then
         printf '%s\n' "for co in env['res.company'].sudo().with_context(active_test=False).search([]): env['alter3d.backup.run'].action_apply_company_post_restore_quarantine(co)" "env.cr.commit()" | docker compose -f compose.prod.yaml run --rm --no-deps -T --entrypoint odoo odoo-prod shell -c /etc/odoo/odoo.conf -d alter3d_prod --no-http
     fi && \
     docker compose -f compose.prod.yaml pull && \
     { bash "$PERMISSIONS_CHECK"; rc=$?; rm -f "$PERMISSIONS_CHECK"; [ "$rc" -eq 0 ]; } && \
     docker compose -f compose.prod.yaml up -d --force-recreate postgres odoo-prod
     ```
   - *(Alternative Linux Bash par flux standard sans copie `/tmp` : `docker compose -f compose.prod.yaml exec -T postgres pg_restore -l < "runtime/backups/${DUMP_FILE}" > /dev/null`, puis `docker compose -f compose.prod.yaml exec -T postgres pg_restore -U alter3d_pg_admin -d alter3d_prod --no-owner --role=alter3d_odoo --exit-on-error < "runtime/backups/${DUMP_FILE}"`.)*
   - Les étapes locales de sauvegarde, vérification pré-suppression (`.sha256`, `pg_restore -l`, `tar -tzf`, marqueur `/tmp/alter3d_restore.verified`), restauration M1 + filestore, recréation locale des conteneurs et rotation de mots de passe sont testées automatiquement par `scripts/verify-postgres-m1-prod-drill.ps1` (`< 180 s`, typiquement `40–75 s` localement avec les images `@sha256` déjà en cache sur l'hôte ; hors `git checkout` et hors temps réseau de `docker compose pull` si d'anciennes images ont été purgées).
7. **Hygiène de publication Git (`SEC5-M1`)**
   - Les captures du manuel et des preuves Playwright sont toujours générées sur une base synthétique isolée (`odoo-test` / `alter3d_test`, zéro ligne WhatsApp réelle).
   - Lors d'une première publication vers un dépôt distant, pousser uniquement un arbre propre consolidé (squash propre sans les anciens tags de travail pré-RC8) afin de ne jamais exposer d'historique contenant des captures de test locales.

8. **Restauration depuis la copie externalisée, en quarantaine (`RC16`, `F4`)**
   - Toujours restaurer d'abord une copie isolée : réseau Docker interne (aucune sortie Internet ni accès à la passerelle hôte), aucune tâche planifiée, aucun secret d'intégration monté, base neutralisée par `odoo neutralize` puis quarantaine post-restauration sur toutes les sociétés (actives et archivées). La commande n'utilise que des volumes `alter3d_odoo_quarantine_*` et refuse de tourner s'ils existent déjà.
     ```bash
     # Lister les sauvegardes externalisées
     rclone lsf alter3d_gdrive:Alter3DPrintBackups/hourly_db --config "$HOME/alter3d-backup/rclone.conf"
     ```
     ```bash
     # Récupérer et déchiffrer une sauvegarde dans un dossier réservé à l'opérateur
     pwsh -File scripts/backup-split-online.ps1 -FetchOffsite \
       -Stamp "<Horodatage>" \
       -MediaStamp "<Horodatage_media>" \
       -OutputDir "$HOME/alter3d-restore/<Horodatage>" \
       -KeyPath "$HOME/alter3d-backup/gdrive_backup.key" \
       -KeyArchiveDir "$HOME/alter3d-backup/key_archive" \
       -RcloneConfigPath "$HOME/alter3d-backup/rclone.conf"
     ```
     `-MediaStamp` est l'horodatage de l'archive `nightly_media` à utiliser (le même que `-Stamp` pour une sauvegarde complète). Si une pièce jointe créée après cette archive manque, la vérification s'arrête et la nomme.
     ```bash
     # Restaurer dans la quarantaine isolée et la vérifier
     bash scripts/restore-quarantine.sh --login admin \
       --dump "$HOME/alter3d-restore/<Horodatage>/alter3d_prod_online_<Horodatage>.dump" \
       --media "$HOME/alter3d-restore/<Horodatage>/alter3d_prod_media_2am_<Horodatage_media>.tar.gz"
     ```
   - **Réussite** : la ligne `QUARANTINE_RESTORE_VERIFIED_OK` (propriétaires PostgreSQL, fichiers du filestore comparés à leurs empreintes, neutralisation, quarantaine complète, aucune sortie réseau ni vers la passerelle hôte, connexion Odoo avec le mot de passe en vigueur au moment de la sauvegarde). Consulter la copie par un tunnel `ssh -N -L 38069:127.0.0.1:38069 deploy@<VPS>`, puis supprimer la copie et les fichiers déchiffrés :
     ```bash
     # Supprimer la quarantaine (aucun volume de production n'est concerné)
     docker compose --env-file runtime/quarantine/quarantine.env -f compose.quarantine.yaml --profile view down -v && \
     rm -rf "$HOME/alter3d-restore/<Horodatage>"
     ```
   - La quarantaine applicative (`action_apply_company_post_restore_quarantine` + `scripts/quarantine_apply_and_verify.py`) couvre l'ensemble des canaux sortants de toutes les sociétés (actives et archivées) : sessions WhatsApp, comptes transporteurs, fournisseurs IA, moteurs vocaux, comptes réseaux sociaux, pixels COD (`alter3d.cod.funnel`) et file d'envoi pixel (`alter3d.pixel.event.outbox`), en plus des crons, serveurs SMTP et serveurs `fetchmail` entrants. Tout compteur non nul fait échouer `quarantine_apply_and_verify.py` (`exit 1`).

8b. **Reprise après perte complète de l'hôte sur un nouveau VPS Linux européen (`F4`)**
   - Si le VPS primaire est définitivement perdu, reconstruire sur un VPS Ubuntu 24.04 neuf (Gravelines / Strasbourg / Paris) **ports `80`/`443` fermés** jusqu'à validation complète :
     1. Appliquer le durcissement initial (voir `docs/LEASEWEB_OPTION_A_DEPLOY.md`) : `ufw` limité à `22/tcp`, Docker, `pwsh`, `rclone`, `python3-cryptography`, dépôt dans `/srv/alter3d_odoo`, nouveau `.env` de production (`ODOO_PROD_SECRETS_GID`), groupe `alter3d-secrets`, droits `0750`/`0640` sur `secrets/`, puis restaurer dans `~/alter3d-backup/` (`chmod 700`) la clé `gdrive_backup.key` conservée hors serveur et reconfigurer `rclone.conf`.
     2. Récupérer et déchiffrer la dernière paire vérifiée (`-FetchOffsite` ci-dessus vers `"$HOME/alter3d-restore/<Horodatage>"`), exécuter d'abord `bash scripts/restore-quarantine.sh` pour prouver l'intégrité SQL + filestore + connexion en quarantaine isolée, puis détruire la quarantaine (`compose.quarantine.yaml --profile view down -v`) en gardant `"$HOME/alter3d-restore/<Horodatage>"` pour la bascule.
     3. Initialiser le volume PostgreSQL M1 vierge avec le **Bloc A** du §2 (`M1_VOLUME_READY`), puis injecter la sauvegarde vérifiée dans `alter3d_prod` et `alter3d_odoo_prod_filestore` avec quarantaine sortante active avant le premier démarrage d'`odoo-prod` :
        ```bash
        # Restauration complète sur le nouveau VPS (après M1_VOLUME_READY du §2 Bloc A)
        RESTORE_DIR="$HOME/alter3d-restore/<Horodatage>" && \
        DUMP_PATH="$RESTORE_DIR/alter3d_prod_online_<Horodatage>.dump" && \
        MEDIA_PATH="$RESTORE_DIR/alter3d_prod_media_2am_<Horodatage_media>.tar.gz" && \
        ( cd "$RESTORE_DIR" && sha256sum -c "$(basename "$DUMP_PATH").sha256" "$(basename "$MEDIA_PATH").sha256" ) && \
        bash scripts/check-prod-permissions.sh && \
        docker compose -f compose.prod.yaml exec -T postgres psql -U alter3d_pg_admin -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS alter3d_prod;" && \
        docker compose -f compose.prod.yaml exec -T postgres psql -U alter3d_pg_admin -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE alter3d_prod OWNER alter3d_odoo;" && \
        docker compose -f compose.prod.yaml exec -T postgres psql -U alter3d_pg_admin -d postgres -v ON_ERROR_STOP=1 -c "REVOKE ALL ON DATABASE alter3d_prod FROM PUBLIC, alter3d_evolution; GRANT CONNECT, TEMPORARY ON DATABASE alter3d_prod TO alter3d_odoo;" && \
        docker compose -f compose.prod.yaml cp "$DUMP_PATH" postgres:/tmp/alter3d_restore.dump && \
        docker compose -f compose.prod.yaml exec -T postgres pg_restore -U alter3d_pg_admin -d alter3d_prod --no-owner --role=alter3d_odoo --exit-on-error /tmp/alter3d_restore.dump && \
        docker compose -f compose.prod.yaml exec -T postgres rm -f /tmp/alter3d_restore.dump && \
        docker run --rm --network none -v alter3d_odoo_prod_filestore:/target_fs -v "$RESTORE_DIR:/in:ro" postgres:16@sha256:3950ad7c3148ca2175ef1b6c36c9efbf78957ae8fbe8b3a5d7c35af50500382f sh -c 'rm -rf /target_fs/filestore /target_fs/sessions && tar -xzf "/in/$1" -C /target_fs && rm -rf /target_fs/sessions && test -d /target_fs/filestore/alter3d_prod' sh "$(basename "$MEDIA_PATH")" && \
        printf '%s\n' "for co in env['res.company'].sudo().with_context(active_test=False).search([]): env['alter3d.backup.run'].action_apply_company_post_restore_quarantine(co)" "env.cr.commit()" | docker compose -f compose.prod.yaml run --rm --no-deps -T --entrypoint odoo odoo-prod shell -c /etc/odoo/odoo.conf -d alter3d_prod --no-http && \
        docker compose -f compose.prod.yaml up -d --wait odoo-prod && \
        rm -rf "$RESTORE_DIR" && \
        echo "HOST_RECOVERY_RESTORE_OK"
        ```
     4. Vérifier que l'ancien serveur est éteint/isolé, pointer les enregistrements DNS `A` (`alter3dprint.com`, `www`, `erp`) vers la nouvelle IP, exécuter la porte d'ouverture complète du `docs/LEASEWEB_OPTION_A_DEPLOY.md` (`check_prod_login.py` refus `admin`/`admin` + acceptation du mot de passe réel + contrôle `/web/signup` en mode invitation `b2b` avant `ufw allow 80/443`), réactiver les minuteries systemd (§1.4), puis réautoriser manuellement les connecteurs externes côté Gérant après contrôle des files d'attente.

---

## 2. Passage en Production : Nettoyer la Simulation & Comptes PostgreSQL Isolés (`SEC-R10 M1`, `SEC-R11 NEW-L2`, `SEC-R12 L2`, `SEC-R13 L1`, `SEC-R14 N1` & `SEC-R15 N1/N2`)

Pour la mise en ligne réelle d'Alter 3D Print (`alter3dprint.com`), trois règles opérationnelles non négociables :

- **Comptes PostgreSQL séparés et non-superutilisateur (`M1`)** : dans `compose.prod.yaml`, `POSTGRES_USER` (`alter3d_pg_admin`) sert uniquement à l'administration du cluster et aux sauvegardes. Le script exécutable `config/postgres-init-prod-roles.sh` (monté dans `/docker-entrypoint-initdb.d/10-init-prod-roles.sh`) crée deux rôles dédiés `NOSUPERUSER NOCREATEROLE NOCREATEDB` : `alter3d_odoo` (propriétaire exclusif de `alter3d_prod`) et `alter3d_evolution` (propriétaire exclusif de `alter3d_evolution`), avec accès croisé révoqué (`REVOKE ALL ON DATABASE`). `scripts/render-prod-config.ps1` refuse de générer `odoo.prod.conf` si `ODOO_DB_USER` ou `EVOLUTION_DATABASE_URI` réutilise `POSTGRES_USER` ou diverge de `EVOLUTION_DB_USER` / `EVOLUTION_DB_PASSWORD` / `EVOLUTION_PROD_DB`.
- **Premier déploiement : installation M1 neuve (le chemin à suivre aujourd'hui, `RC15-N1`)** : le premier déploiement d'Alter 3D Print part d'un hôte sans volume `alter3d_odoo_prod_pgdata`. Préparer d'abord `.env` et les droits de `secrets/` (voir `docs/LEASEWEB_OPTION_A_DEPLOY.md`), installer PowerShell 7 (`pwsh`), puis exécuter les blocs A et B depuis le compte de déploiement **non-root**, membre du groupe `docker`. Le bloc A refuse de continuer si le volume PostgreSQL de production existe déjà :
  ```bash
  # Bloc A : volume absent, configuration rendue, rôles M1 créés
  test "$(id -u)" -ne 0 && \
  PROD_VOLUMES="$(docker volume ls --format '{{.Name}}')" && \
  ! printf '%s\n' "$PROD_VOLUMES" | grep -qx 'alter3d_odoo_prod_pgdata' && \
  mkdir -p runtime/config secrets && \
  ( umask 077 && pwsh -File scripts/render-prod-config.ps1 ) && \
  SECRETS_GID="$(bash scripts/check-prod-permissions.sh --gid-only)" && \
  sudo chown "$(id -un):$SECRETS_GID" runtime/config/odoo.prod.conf && \
  chmod 0640 runtime/config/odoo.prod.conf && \
  bash scripts/check-prod-permissions.sh && \
  docker compose -f compose.prod.yaml up -d --wait postgres && \
  for i in $(seq 1 60); do docker compose -f compose.prod.yaml logs postgres | grep -q '\[M1-OK\]' && docker compose -f compose.prod.yaml exec -T postgres pg_isready -q -h 127.0.0.1 && break; sleep 2; done && \
  docker compose -f compose.prod.yaml logs postgres | grep -q '\[M1-OK\]' && \
  docker compose -f compose.prod.yaml exec -T postgres pg_isready -q -h 127.0.0.1 && \
  echo "M1_VOLUME_READY"
  ```
  Après `M1_VOLUME_READY`, installer les modules puis démarrer Odoo :
  ```bash
  # Bloc B : installation des modules sur la base M1 vide, puis démarrage d'Odoo
  bash scripts/check-prod-permissions.sh && \
  docker compose -f compose.prod.yaml exec -T postgres pg_isready -q -h 127.0.0.1 && \
  docker compose -f compose.prod.yaml run --rm --no-deps -T odoo-prod odoo -c /etc/odoo/odoo.conf -d alter3d_prod -i "web_responsive,web_company_context_highlight,web_notify,alter3d_core,alter3d_security,alter3d_contacts,alter3d_inventory,alter3d_files,alter3d_finance,alter3d_sales,alter3d_print_engine,alter3d_filament,alter3d_printer_hub,alter3d_bambu_iot,alter3d_molds,alter3d_maintenance,alter3d_candles,alter3d_shipping,alter3d_whatsapp,alter3d_documents,alter3d_analytics,alter3d_ai_copilot,alter3d_ops_hardening,alter3d_workspace_ui,alter3d_ecommerce,alter3d_landing_cod,alter3d_ads_roi,alter3d_social_hub,alter3d_export" --without-demo=True --stop-after-init && \
  docker compose -f compose.prod.yaml up -d --wait odoo-prod && \
  echo "M1_FIRST_INSTALL_OK"
  ```
  Si le bloc A s'arrête après le démarrage de `postgres`, ne supprimer aucun volume : lire `docker compose -f compose.prod.yaml logs postgres`, confirmer que le volume vient bien de cette installation, puis reprendre à la ligne `up -d --wait postgres`. Si `[M1-OK]` reste absent des journaux (le script d'initialisation ne se rejoue pas sur un volume déjà créé), le lancer avec `docker compose -f compose.prod.yaml exec -T postgres bash /docker-entrypoint-initdb.d/10-init-prod-roles.sh` (il est idempotent), vérifier qu'il affiche `[M1-OK]`, puis passer au bloc B. Un bloc B interrompu se relance en entier.
  **Rien n'est ouvert au public à ce stade (`RC16-L1`, `F2`)** : les ports `80`/`443` restent fermés. Changer le mot de passe du compte `admin` (valeur initiale d'Odoo : `admin`) par un tunnel SSH `ssh -N -L 28069:127.0.0.1:28069 deploy@<VPS>` (voir `docs/LEASEWEB_OPTION_A_DEPLOY.md`), puis ouvrir l'accès public uniquement par le bloc du guide OVH §2.5, qui prouve d'abord que `admin`/`admin` est refusé, que le nouveau mot de passe fonctionne et que `/web/signup` est verrouillé sur invitation (`b2b`).
- **Rotation des mots de passe sur un volume existant (`RC12-L2`, `RC15-N2`, `RC16-N1`, `RC16-N2`)** : un simple `docker compose restart` ne recharge **pas** `.env`. Mettre à jour `ODOO_DB_PASSWORD`, `EVOLUTION_DB_PASSWORD` et `EVOLUTION_DATABASE_URI` dans `.env` (une valeur contenant `$` s'écrit entre apostrophes ; dans l'URI, `$` s'écrit `%24`), prévenir l'équipe (courte interruption), puis lancer depuis le compte de déploiement **non-root**, de préférence dans `tmux` :
  ```bash
  # Rotation des mots de passe PostgreSQL
  bash scripts/rotate-prod-db-passwords.sh --login admin
  ```
  Avant toute modification, le script vérifie `sudo`, demande le mot de passe Odoo du compte `--login`, contrôle `.env` par un rendu temporaire, valide le groupe dédié et les droits de `odoo.prod.conf` et `secrets/` (`scripts/check-prod-permissions.sh`, relancé avant la recréation d'`odoo-prod`), compare les valeurs que Docker Compose donnera à PostgreSQL avec celles qu'Odoo recevra, et refuse un mot de passe Odoo incorrect. Après la modification des rôles, il ne demande plus rien : nouveau rendu, recréation d'`odoo-prod` (et d'`evolution-api` s'il existe) avec attente de leur démarrage, contrôle des nouveaux mots de passe, refus des anciens et connexion Odoo réelle. **Seule la ligne `ROTATION_VERIFIED_OK` signifie que la rotation a réussi.** En cas d'interruption (Ctrl-C, session SSH coupée, erreur) : avant l'étape `role-update`, aucun mot de passe de base n'a changé ; à partir de cette étape, Odoo peut ne plus se connecter. Dans les deux cas, corriger la cause et relancer le script : chaque étape se rejoue. Une session SSH coupée n'arrête le script qu'à la fin de l'étape en cours : tant qu'elle n'est pas terminée, une relance est refusée (`another rotation is still running`). Les étapes sont journalisées, sans secret, dans `runtime/logs/rotate-prod-db-passwords.log`.
  Si le script indique `PREVIOUS_PASSWORD_CHECK ... skipped` (relance après interruption), vérifier à la main que les anciens mots de passe sont refusés : chaque commande doit répondre `FATAL: password authentication failed`. Un résultat `SELECT` signifie que l'ancien mot de passe fonctionne encore ; une autre erreur ne prouve rien.
  ```bash
  PGPASSWORD='<ANCIEN_MDP_ODOO>' docker compose -f compose.prod.yaml exec -T -e PGPASSWORD postgres psql -h postgres -U alter3d_odoo -d alter3d_prod -c "SELECT 1;"
  PGPASSWORD='<ANCIEN_MDP_EVOLUTION>' docker compose -f compose.prod.yaml exec -T -e PGPASSWORD postgres psql -h postgres -U alter3d_evolution -d alter3d_evolution -c "SELECT 1;"
  ```
  *(Le script de rotation vise le VPS Linux ; le drill Windows `scripts/verify-postgres-m1-prod-drill.ps1` conserve sa propre séquence.)*
- **Volume pré-M1 : procédure exécutable retirée (`RC13-L1`, `RC14-N1`, `RC15-N1`)** : une migration pré-M1 ne concernerait qu'un hôte déployé **avant M1**. Aucun hôte de ce type n'était connu lors de la revue RC15, et le premier déploiement actuel suit l'installation M1 neuve ci-dessus. Les commandes de migration, dont la suppression du volume, ne figurent plus dans ce guide : telles qu'écrites, elles s'arrêtaient au chargement de Compose et ne sauvegardaient pas la base WhatsApp. PostgreSQL 16 interdit de retirer l'attribut `SUPERUSER` au rôle initial créé par `initdb` (`OID 10` : `The bootstrap user must have the SUPERUSER attribute`), donc un volume initialisé avec `POSTGRES_USER=alter3d_odoo` ne se rétrograde pas sur place. Si un tel hôte est découvert, ne rien supprimer et ne pas lancer `down -v`. Une nouvelle procédure devra être rédigée, revue, approuvée par le Gérant puis répétée sur une copie jetable. Elle devra traiter au minimum :
  1. **L'ordre des variables Compose** : `compose.prod.yaml` interpole tous les services au chargement et exige `POSTGRES_USER`, `POSTGRES_PASSWORD`, `ODOO_DB_USER`, `ODOO_DB_PASSWORD`, `EVOLUTION_DB_USER`, `EVOLUTION_DB_PASSWORD`, `EVOLUTION_API_KEY` et `EVOLUTION_DATABASE_URI`, même pour `ps` ou `down`. Elles doivent exister dans `.env` avant la première commande, avec `POSTGRES_USER` laissé sur l'ancien rôle tant que les sauvegardes (qui se connectent avec lui) ne sont pas terminées.
  2. **Des sauvegardes Odoo et Evolution vérifiées** : `alter3d_prod` avec son filestore **et** `alter3d_evolution`, chaque fichier contrôlé par `.sha256` puis `pg_restore -l` ou `tar -tzf`.
  3. **L'état des instances WhatsApp** : conserver et sauvegarder le volume `alter3d_odoo_prod_evolution_instances`, puis vérifier les deux lignes après restauration. Un ré-appairage QR éventuel doit être prévu et accepté avant de commencer.
  4. **Une barrière avant suppression dans la même exécution** : un marqueur effacé au début, créé par les vérifications de cette exécution et exigé par l'étape destructive ; tout échec arrête la séquence.
  5. **Une reprise testée depuis l'archive à froid** : restaurer l'archive de l'ancien volume dans un volume neuf avec l'ancienne image et les anciens identifiants, démarrer et contrôler les deux bases. Conserver l'archive jusqu'à la validation complète.
- **Déconnexion mobile globale (`N2` / `logout_gen`)** : lorsqu'un utilisateur se déconnecte depuis un téléphone ou via `/alter-mobile/api/session` (`action: "logout"`), le compteur `logout_gen` de cet utilisateur est incrémenté, ce qui révoque immédiatement tous ses jetons mobiles actifs sur tous ses appareils.
- **Option recommandée (100 % vierge)** : suivre « Premier déploiement » ci-dessus (base `alter3d_prod` neuve, `--without-demo=True`, 26 modules Alter 3D Print), créer uniquement les comptes réels d'Amine, Chahine et de l'équipe, et garder `alter3d_dev` comme bac à sable de test.
- **Option rapide sur `alter3d_dev`** :
  - **Prérequis de sécurité (`SEC4-L4`)** : `purge_simulation_for_golive.py` refuse de s'exécuter tant qu'une ligne WhatsApp, transporteur, IA ou vocale est en mode `live` (`live_authorized = True`). Déconnecter / repasser temporairement ces lignes en mode `simulation` (`live_authorized = False`) avant la purge — ou préférer l'option recommandée sur une base vierge `alter3d_prod`.
  1. Copier le script dans le conteneur puis lancer l'aperçu sans suppression :
     ```bash
     docker compose cp scripts/purge_simulation_for_golive.py odoo-dev:/tmp/purge_simulation_for_golive.py
     docker compose exec -T odoo-dev python3 /tmp/purge_simulation_for_golive.py --db alter3d_dev
     ```
  2. Nettoyage confirmé (uniquement sur votre accord explicite) :
     ```bash
     docker compose exec -T odoo-dev python3 /tmp/purge_simulation_for_golive.py --db alter3d_dev --confirm-wipe-simulation
     docker compose exec -T -u root odoo-dev rm -f /tmp/purge_simulation_for_golive.py
     ```

---

## 3. Brancher un Vrai Modèle IA et ElevenLabs Sans Fuite de Données

L'ERP protège vos données par architecture (**Zero-Trust `AI-01` & Loi 18-07**) :

1. **Ce qui ne quitte jamais votre serveur & protection des clés**
   - Les outils sensibles (`Coûts fournisseurs`, `Marges`, `Soldes Banque/CCP/Espèces`, `Actionnariat 60/40`, `KPI Financiers`, `Activité Équipe`, et le **répertoire Clients CRM**) sont traités **100 % localement** (moteur ERP ou Ollama local sur votre machine). Ils ne sont jamais envoyés vers OpenAI, Gemini, Claude ou DeepSeek.
   - **Conformité Loi 18-07 (sortie Cloud)** : avant tout appel vers un modèle Cloud externe, `alter3d.ai.scrubber` pseudonymise automatiquement les noms de clients (`Client #ID`), supprime les villes/wilayas, adresses et numéros de suivi transporteur (`tracking_number`), et masque les téléphones (`05/06/07`), e-mails, RIB/IBAN, coûts, marges et clés API.
   - **Stockage des clés API (`RC-4`)** : les clés API sont restreintes côté serveur aux seuls Gérants (masquées à l'écran `••••`, bloquées en lecture, recherche, tri et export pour tous les autres rôles). Elles restent stockées en colonne `Char` non chiffrée dans PostgreSQL : la base PostgreSQL et les dumps locaux (`runtime/backups/*.dump`) reposent sur les droits d'accès stricts du serveur hôte, tandis que les archives de sauvegarde externalisées sont chiffrées en `AES-256-GCM` (`backup-split-online.ps1`).
   - **Contrôle des coûts et SSRF (`SEC5-L2`)** : chaque question est plafonnée à `2 000` caractères, le plafond journalier (`max_daily_tokens`) réserve le pire cas sous verrou SQL avant l'appel puis se réconcilie sur les jetons réels renvoyés par le fournisseur, les audios ElevenLabs sont mis en cache privé par empreinte SHA-256 + limités par minute/jour, les URLs Cloud sont filtrées par liste blanche HTTPS port 443 + DNS global, et Ollama local est verrouillé sur `127.0.0.1 / localhost / host.docker.internal:11434/api/chat`.

2. **Option A — 100 % Privé et Gratuit : Ollama Local ($0) [Recommandé par défaut]**
   - Installer Ollama sur votre PC ou serveur (`ollama pull qwen2.5:7b`).
   - Dans Odoo : **Assistant → Passerelle IA & Vocaux → Fournisseurs IA → Ollama Local ($0 Privé sur PC)**.
   - Cocher **Autorisation Gérant (Live)**, passer **Mode Transport** à `Live`, cocher **Fournisseur par défaut**, puis **Enregistrer**.
   - Aucune donnée ne quitte jamais votre PC/serveur.

3. **Option B — Modèle Cloud (Gemini / OpenAI / Claude / DeepSeek)**
   - Ouvrir **Assistant → Passerelle IA & Vocaux → Fournisseurs IA**.
   - Sélectionner **Google Gemini 2.5 Flash** (ou créer OpenAI / Anthropic Claude / DeepSeek).
   - Coller votre clé API dans **Clé API Fournisseur** (champ masqué `••••`), cocher **Autorisation Gérant (Live)**, fixer un plafond journalier (`max_daily_tokens`, ex. `100000`), passer en **Live** et marquer **Par défaut**.
   - Le budget `max_daily_tokens` réserve la taille maximale de la requête avant envoi puis ajuste le compteur sur la consommation réelle (`usage` / `usageMetadata`) renvoyée par le fournisseur.

4. **Option C — Voix Réelle ElevenLabs (Bouton « Écouter » + Vocaux WhatsApp)**
   - Ouvrir **Assistant → Passerelle IA & Vocaux → Moteurs Vocaux (.ogg/opus)**.
   - Sélectionner **ElevenLabs Alter 3D Print Voice**.
   - Coller votre **ElevenLabs Voice ID** (ex. voix multilingue FR/Arabe/EN ou votre voix clonée autorisée), garder le modèle `eleven_multilingual_v2`, coller la **Clé API ElevenLabs**, cocher **Autorisation Gérant**, passer en **Live** et **Par défaut**.
   - Cliquer sur **Écouter** génère un vrai audio `.ogg/opus` mis en cache privé par message : les clics suivants relisent le fichier en cache sans refacturer ElevenLabs.
