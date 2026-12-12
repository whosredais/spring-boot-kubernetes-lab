# Déploiement Spring Boot sur Kubernetes

Lab de Mohamed Reda Boujir : image disponible dans un registre → Deployment → Service → scaling `2 → 5 → 2` → rolling update → image défectueuse → diagnostic → rollback. Les manipulations sont exécutées sur un vrai cluster Minikube local, avec des preuves JSON et des tests HTTP.

## Application et adaptations du support

L'adresse GHCR du support a refusé l'accès anonyme lors de la vérification. L'image HTML `springcommunity/spring-petclinic:3.5.0` est seulement ARM64 et ne convient pas à ce nœud AMD64. Le lab utilise donc **Spring PetClinic REST**, maintenu dans l'organisation du projet PetClinic :

| Nom dans le lab | Version réelle | Image publique |
| --- | --- | --- |
| v1 | 3.4.3 | `springcommunity/spring-petclinic-rest:3.4.3` |
| v2 | 4.0.2 | `springcommunity/spring-petclinic-rest:4.0.2` |

Les digests complets sont fixés dans les manifestes et dans `images.json`. Deux véritables versions de la même application Spring Boot sont utilisées, avec les mêmes endpoints. Les images sont déjà publiées sur Docker Hub : le lab autorise leur utilisation directe, donc aucun mot de passe Docker Hub, PAT ou nouveau push personnel n'est nécessaire.

Le port d'origine de PetClinic REST est 9966. La variable `SERVER_PORT=8080` le remplace pour garder le port du lab. La métadonnée Docker `ExposedPorts` est absente dans ces images ; cela n'empêche pas le serveur d'écouter ni Docker/Kubernetes de publier ce port. Le contrôle HTTP est la vérification effective.

L'application est une API REST, sans la page HTML PetClinic classique à la racine. URLs utiles :

```text
/petclinic/api/owners
/petclinic/api/vets
/petclinic/swagger-ui/index.html
/petclinic/actuator/health/liveness
/petclinic/actuator/health/readiness
/petclinic/actuator/info
```

`/` peut renvoyer 404 ; les contrôles utilisent les vrais endpoints. L'API retourne les données de démonstration : dix propriétaires et six vétérinaires. `actuator/info` expose la version réelle du build, utilisée pour vérifier le changement et le rollback.

## Manifestes fournis

| Fichier | Rôle |
| --- | --- |
| `namespace.yaml` | Namespace dédié `spring-boot-lab` |
| `deployment.yaml` | Version v1, deux réplicas, ressources et probes |
| `deployment-v2.yaml` | Même configuration avec l'image v2 |
| `deployment-broken.yaml` | Image au tag volontairement inexistant et délai de progression réduit |
| `service.yaml` | Service NodePort, port 80 → 8080, NodePort fixé à 30080 |
| `service-loadbalancer.yaml` | Variante à utiliser sur un environnement fournissant un LoadBalancer |

Tous les sélecteurs du Deployment et du Service correspondent à `app: spring-boot-app`. Les appels du script fixent explicitement le contexte et le namespace.

## Environnement local et ressources

Minikube 1.39.0, Kubernetes et kubectl 1.37.0, un nœud avec deux CPU et une limite mémoire de 4 Go. Le profil `codex-spring-k8s` est distinct du profil du précédent lab. Son kubeconfig reste dans `work/`, hors du dépôt et du ZIP. Le cache Minikube est partagé pour éviter des téléchargements inutiles ; les ressources applicatives restent dans un namespace séparé.

Chaque Pod demande 100 millicœurs et 256 MiB, avec une limite de 750 millicœurs et 384 MiB. Les réglages JVM fixent notamment un heap maximal de 128 MiB. Ils ont été testés pour cet exercice ; ils ne constituent pas un dimensionnement de production.

PetClinic utilise une base H2 en mémoire par Pod. Les réplicas n'ont donc **pas une base partagée**. Les tests du lab sont en lecture seule. Une véritable application à plusieurs réplicas nécessite une base externe partagée et une réflexion sur les sessions et la persistance.

## Probes et mise à jour progressive

`MANAGEMENT_ENDPOINT_HEALTH_PROBES_ENABLED=true` active les groupes de santé Actuator, y compris pendant les tests Docker locaux. Seuls `health` et `info` sont exposés.

- `startupProbe` laisse jusqu'à cinq minutes au démarrage. Tant qu'elle n'a pas réussi, les probes de disponibilité et de vie ne s'exécutent pas.
- `readinessProbe` vérifie `/petclinic/actuator/health/readiness` et contrôle l'admission du Pod dans les endpoints prêts du Service.
- `livenessProbe` vérifie `/petclinic/actuator/health/liveness` ; des échecs répétés conduisent le kubelet à redémarrer le conteneur.

Le Deployment utilise `maxUnavailable: 0`, `maxSurge: 1` et `minReadySeconds: 2`. Il garde les anciennes copies disponibles jusqu'à ce que les nouvelles soient prêtes, sous réserve des ressources et des autres conditions de disponibilité.

Le contrôle de continuité effectue des requêtes depuis un Pod vers le DNS du Service, avant, pendant et jusqu'à la fin de la transition. Un port-forward n'est pas utilisé pour ce test, car il est attaché à un seul Pod. Les compteurs mesurés sont dans `LAB-RESULTATS.json` ; une série de succès HTTP n'est pas une garantie absolue d'absence d'interruption.

## Exécuter le lab

Prérequis : Docker Desktop, Minikube, kubectl compatible et Python 3. Dans ce dépôt, sous PowerShell :

```powershell
.\Lab.ps1 -Action Prepare
python .\run_lab.py --kubectl kubectl --kubeconfig "$PWD\.local\kubeconfig" --context codex-spring-k8s --proofs "$PWD\preuves-rejeu"
```

Le script refuse de remplacer un namespace `spring-boot-lab` déjà présent. Pour rejouer un lab existant, l'inspecter puis utiliser `Lab.ps1 -Action CleanNamespace`. Ce nettoyage est limité au namespace étiqueté du lab. Ne pas exécuter l'exercice contre un cluster de production.

Pour une session de commandes manuelles :

```powershell
$env:MINIKUBE_HOME = "$PWD\.local\minikube-home"
$env:KUBECONFIG = "$PWD\.local\kubeconfig"
kubectl --context codex-spring-k8s apply -f namespace.yaml
kubectl --context codex-spring-k8s apply -f deployment.yaml -f service.yaml
kubectl --context codex-spring-k8s -n spring-boot-lab rollout status deployment/spring-boot-deployment
kubectl --context codex-spring-k8s -n spring-boot-lab get pods,deployments,services
kubectl --context codex-spring-k8s -n spring-boot-lab logs -l app=spring-boot-app --tail=80
kubectl --context codex-spring-k8s -n spring-boot-lab scale deployment spring-boot-deployment --replicas=5
kubectl --context codex-spring-k8s -n spring-boot-lab rollout status deployment/spring-boot-deployment
kubectl --context codex-spring-k8s -n spring-boot-lab scale deployment spring-boot-deployment --replicas=2
kubectl --context codex-spring-k8s apply -f deployment-v2.yaml
kubectl --context codex-spring-k8s -n spring-boot-lab rollout status deployment/spring-boot-deployment
```

Une commande `scale` change la consigne dans l'API. Réappliquer un fichier comportant `replicas: 2` remet cette valeur. La création et le démarrage des Pods prennent du temps ; le scaling n'est pas instantané.

## Version défectueuse et rollback

```powershell
kubectl --context codex-spring-k8s apply -f deployment-broken.yaml
kubectl --context codex-spring-k8s -n spring-boot-lab rollout status deployment/spring-boot-deployment --timeout=150s
kubectl --context codex-spring-k8s -n spring-boot-lab get pods
kubectl --context codex-spring-k8s -n spring-boot-lab get events --field-selector type=Warning
kubectl --context codex-spring-k8s -n spring-boot-lab describe pod NOM_DU_POD_EN_ECHEC
kubectl --context codex-spring-k8s -n spring-boot-lab rollout undo deployment/spring-boot-deployment
kubectl --context codex-spring-k8s -n spring-boot-lab rollout status deployment/spring-boot-deployment
kubectl --context codex-spring-k8s -n spring-boot-lab rollout history deployment/spring-boot-deployment
```

Une image introuvable produit `ErrImagePull` puis `ImagePullBackOff`, plutôt qu'un CrashLoopBackOff. Le conteneur n'ayant pas démarré, `describe` et les événements sont plus utiles que des logs applicatifs inexistants.

Le script vérifie le vrai motif `ProgressDeadlineExceeded` du Deployment et pas seulement un timeout du client. Il constate que les deux anciennes copies v2 restent prêtes et servent l'API, puis lance **explicitement** `rollout undo`. Kubernetes ne réalise pas automatiquement ce rollback à l'expiration du délai. La version `4.0.2` est ensuite vérifiée dans l'API Actuator.

Le rollback restaure le template du Pod. La propriété du Deployment `progressDeadlineSeconds`, abaissée à 60 pour l'exercice, est rétablie explicitement à 300 par le script. L'état final attendu est deux réplicas de v2. Réappliquer `deployment-v2.yaml` permet aussi de réaligner l'ensemble de la configuration déclarée. Une restauration de Pods ne restaure pas des données ou un schéma de base de données.

## Accéder à l'API sous Windows

```powershell
.\Lab.ps1 -Action Open -Port 8089
```

Ouvrir `http://localhost:8089/petclinic/api/owners` ou `http://localhost:8089/petclinic/swagger-ui/index.html`. Le terminal doit rester ouvert ; `Ctrl+C` arrête le transfert de port.

Le NodePort 30080 est fixé explicitement dans le manifeste ; il n'est pas un port aléatoire à deviner. Avec le driver Docker sous Windows, l'IP interne du nœud Minikube peut ne pas être directement routable. Le port-forward local fournit alors un accès simple. Un Service LoadBalancer demande un fournisseur ou une solution locale adaptée ; il ne crée pas systématiquement une IP publique.

## Logs, événements et limites

Utiliser `get pods -o wide`, `describe pod`, `logs`, `get endpointslices` et `get events --sort-by=.metadata.creationTimestamp`. Les EndpointSlices recensent les destinations du Service, avec leur état de disponibilité.

Les événements Kubernetes sont temporaires ; le lab en exporte une copie JSON avant l'arrêt. Prometheus et Grafana ne sont pas, à eux seuls, un stockage automatique des événements Kubernetes : leur conservation nécessite un collecteur ou une solution de journalisation appropriée.

Le cluster n'a qu'un nœud. Plusieurs réplicas protègent contre certains incidents de Pod ou de processus, pas contre la panne de cette machine. Les limites de mémoire, le temps de démarrage, les probes et la base partagée restent à dimensionner pour une utilisation réelle.

## Arrêt et fichiers privés

```powershell
.\Lab.ps1 -Action Stop
```

Le profil est arrêté après les vérifications pour libérer sa mémoire. `Start` ou `Open` le reprend en conservant le Deployment et son Service. Aucun contexte kubectl global n'est remplacé. Les kubeconfigs, clés et certificats privés restent exclus du dépôt et du ZIP.

Sources : [projet PetClinic REST](https://github.com/spring-petclinic/spring-petclinic-rest), [images et versions Docker Hub](https://hub.docker.com/r/springcommunity/spring-petclinic-rest/tags), [probes Kubernetes](https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/), [Deployments et rollback](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/).

## Résultats vérifiés le 12 décembre 2026

| Étape | Observation |
| --- | --- |
| Images Docker | Deux images AMD64, API et probes HTTP 200/UP vérifiées localement |
| Déploiement initial | Deux réplicas prêts de PetClinic REST 3.4.3 |
| Scaling | 2 → 5 → 2 Pods prêts, Service conservé |
| Rolling update | Passage réel à 4.0.2, 442 requêtes internes réussies, aucune erreur observée |
| Mauvaise image | ErrImagePull/ImagePullBackOff et ProgressDeadlineExceeded constatés ; deux copies v2 saines conservées |
| Échec et rollback | 230 requêtes internes réussies, aucune erreur observée pendant cette séquence |
| Retour arrière | Version 4.0.2 et API HTTP 200 vérifiées après rollout undo |
| État final | Deux réplicas v2 et Service NodePort ; profil arrêté après validation pour libérer la RAM |

Voir [LAB-RESULTATS.json](LAB-RESULTATS.json) et le dossier `preuves/` de ce dépôt pour les résultats principaux. Le ZIP fourni contient tous les snapshots, les événements et les logs détaillés.
