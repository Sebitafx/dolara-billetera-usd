# Verificación local de seguridad de la billetera USD

Desde la raíz del proyecto, en PowerShell, ejecutar

```powershell
python -u security/run.py
```

El ejecutor indica el resultado de cada control y al terminar imprime la ruta de `report.html`. El archivo `hallazgos.html` de la misma carpeta reúne los asuntos abiertos por prioridad para presentarlos aparte. Cada ejecución conserva su carpeta en `reports/security/`, excluida de Git. También hay versiones Markdown y JSON, y JUnit para los casos de Vitest. El resumen se actualiza tras cada control. La marca `completo` permite distinguir una ejecución interrumpida.

## Instalación en otro equipo Windows x64

Usar Python 3.10 o posterior, Git, Node compatible con el backend y PostgreSQL local con `pgcrypto`. Añadir el directorio `bin` de PostgreSQL al PATH de la sesión. Para instalar los componentes de desarrollo en un checkout nuevo y descargar Trivy con verificación SHA-256, ejecutar

```powershell
npm.cmd ci --prefix backend
& ./security/install-trivy.ps1
python -u security/run.py
```

Los dos lockfiles deben estar presentes. Trivy consulta el catálogo de avisos descargado en el equipo e incluye dependencias de desarrollo. Cuando el catálogo vence, se requiere conexión para actualizarlo. El escaneo usa `--offline-scan`, telemetría desactivada y comprobaciones de configuración incluidas o en caché. El JSON identifica la versión del analizador y la fecha de su catálogo. [Documentación de Trivy](https://trivy.dev/docs/latest/references/configuration/cli/trivy_filesystem/)

## Controles y límites de la evidencia

| Activo o riesgo | Comprobación local | Evidencia que se guarda |
|---|---|---|
| Identidad y saldo USD de cada titular | Peticiones en proceso con Supertest, PIN almacenado con scrypt, autorización por titular, rechazo de montos ambiguos, bloqueo y revocación | Estado individual de las aserciones y duración en `api.json` y JUnit |
| Duplicación de operaciones y sobregiro | Reintentos y operaciones concurrentes con cuentas ficticias en PostgreSQL exclusivo de la ejecución | Estado de los casos de idempotencia, saldos finales y rechazo de sobregiro en la suite de API |
| Cabeceras de respuesta | Respuesta de salud con CSP y nosniff, respuesta 404 de API con no-store | Casos HTTP en `api.json` |
| Dominio de depósitos y cálculo monetario | Transiciones de estado, precisión y redondeo | `dominio.json` y JUnit |
| Ejecución dinámica y confianza en contenido Angular | Cinco reglas sintácticas sobre llamadas explícitas en TypeScript del frontend y backend | Reglas y archivos analizados en `codigo.json`. La resolución de alias, el flujo de datos y las plantillas HTML quedan pendientes |
| Credenciales en el árbol de trabajo | Reglas integradas de secretos de Trivy, con exclusiones de VCS, dependencias, compilaciones, cachés y reportes | Tipo de regla y ubicación. Los valores detectados y la salida cruda del escáner se mantienen fuera del reporte |
| Docker, Kubernetes y CloudFormation | Configuración declarada del proyecto y de observabilidad | Archivo, línea cuando está disponible, regla, severidad y acción propuesta en `iac.json` |
| Cadena de suministro npm | Versiones resueltas de backend y frontend comparadas individualmente con el catálogo | Identificador del aviso, paquete, versión, ámbito según lockfile y versiones corregidas si existen |

El modelo de amenazas local prioriza el límite entre titulares, el registro de movimientos y las configuraciones y paquetes capaces de afectar al servicio. La matriz selecciona controles aplicables usando ASVS como referencia. El denominador de cobertura cuenta los siete controles registrados en la política. La certificación ASVS, una revisión exhaustiva de la aplicación y las pruebas de penetración manuales quedan fuera de esa cifra. [OWASP ASVS](https://asvs.owasp.org/)

El clúster de prueba escucha únicamente en loopback y usa contraseña aleatoria. El ejecutor crea su directorio temporal y sobrescribe la conexión de la suite antes de iniciarla. Las pruebas HTTP usan adaptadores ficticios. Los manifiestos se evalúan con sus valores estáticos. La configuración efectiva de AWS o Kubernetes, las imágenes construidas y el tráfico de un despliegue requieren evidencia independiente.

## Política e interpretación

`policy.json` define los siete controles obligatorios. Una detección alta o crítica, un posible secreto, un caso obligatorio incumplido o un error de herramienta impiden la aprobación local. El reporte distingue observaciones, controles que bloquean y errores de ejecución. Una coincidencia en un lockfile acredita la presencia de una versión señalada. El ámbito de instalación y la ruta real de uso permiten priorizar su revisión posterior.

| Código de salida | Significado |
|---:|---|
| 0 | Evaluación completa sin condiciones bloqueantes |
| 1 | Evaluación completa con hallazgos o regresiones bloqueantes |
| 2 | Al menos un control no pudo evaluarse correctamente |

Cada carpeta registra hora UTC, revisión Git, huella de archivos versionados y no ignorados, detalle por prueba, avisos abiertos y comparación con el informe finalizado anterior bajo la misma política. La comparación cuenta detecciones por ubicación. Un mismo aviso puede afectar a ambos lockfiles. Los reportes permanecen locales. La decisión se emite como código de salida para consumo manual o automatizado.

## Periodicidad

En este equipo la automatización de Codex **Seguridad local de la billetera USD** ejecuta el mismo comando los lunes a las 09:00, hora de Lima. El horario se puede editar o pausar en Automatizaciones de Codex. La ejecución requiere que el equipo y Codex estén disponibles. Conviene ejecutar el mismo comando tras cambios de autenticación, contabilidad, lockfiles o manifiestos para obtener evidencia inmediata. La revisión de los hallazgos corresponde a una etapa posterior.

## Despliegue desde GitHub Actions

Cada push a `main` y cada ejecución manual del workflow de despliegue pasan por la misma cola. En la pestaña Actions, **Run workflow → main → solo_verificar** permite ensayar las etapas de seguridad hasta la instancia. La publicación, el aviso al integrador y el cambio del release activo requieren una ejecución de despliegue aprobada. En una rama distinta de `main`, la opción `solo_verificar` ejecuta la suite funcional incluso si el control de fuentes bloquea. En `codex/verificacion-seguridad-ci`, con `solo_verificar` y las variables de demostración configuradas, GitHub empaqueta el commit y usa OIDC, S3 y SSM para verificar las dos imágenes en la EC2 de pruebas. El ensayo termina tras guardar los informes. Las demás ramas de ensayo, y la misma rama cuando falta el ID de demostración, usan el runner de GitHub. GitHub ordena por llegada a la cola y admite hasta 100 ejecuciones pendientes por grupo. [Control de concurrencia de GitHub](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)

| Orden | Dónde | Qué debe verificarse para avanzar | Evidencia |
|---|---|---|---|
| 1 | Runner Ubuntu | Siete controles de `policy.json`, secuenciales. Las pruebas de API tienen su propio PostgreSQL temporal | Artefacto `seguridad-fuentes-<run>-<intento>`, incluso si bloquea |
| 2 | Runner Ubuntu | Suite completa contra el servicio PostgreSQL de CI, compilación de ambos componentes y lint de OpenAPI | Registro de pasos de Actions |
| 3 | Runner Ubuntu | Construcción Linux/AMD64, exportación de imágenes y empaquetado del commit | SHA-256 de las dos imágenes, del código y del analizador |
| 4 | EC2 de la billetera | SSM verifica las huellas y ejecuta Trivy sobre los tar de backend y frontend, uno tras otro. Se intenta el segundo análisis aunque el primero encuentre avisos | JSON por imagen, severidades, versiones de paquetes y analizador, huella del tar. GitHub conserva `seguridad-imagenes-<run>-<intento>` y `resumen.md` durante 30 días |
| 5 | EC2 con K3s | Comprueba nuevamente el manifiesto y las dos aprobaciones antes de la primera importación. Kustomize aplica las imágenes aprobadas y después se verifican API, MCP y web | ID de comando SSM, logs del rollout, commit desplegado y anotación del release |
| 6 | Runner Ubuntu | Verifica salud pública y versión OpenAPI, carga en GHCR el mismo tar del backend y avisa al integrador | Registro del workflow y etiqueta del commit |

Un fallo anterior deja las siguientes etapas pendientes. En el análisis de imágenes, una herramienta fallida, un informe ausente o una huella distinta bloquean el despliegue. La EC2 utiliza `flock` como segunda protección frente a dos operaciones simultáneas. Los controles del runner y el escáner de imágenes trabajan sobre código, datos ficticios y archivos de release. El servicio en ejecución solo recibe las verificaciones de salud y contrato previstas tras el rollout. La imagen de PostgreSQL y los componentes administrados del clúster quedan fuera del escaneo de las dos imágenes construidas.

### Configuración inicial de la cuenta y del repositorio

1. Usar la EC2 Linux AMD64 de la billetera administrada por SSM, con K3s, `kubectl`, AWS CLI, Bash, Python 3, `flock` y espacio en `/var/tmp` para los tar. Debe poder leer el bucket y descargar las actualizaciones del catálogo de Trivy. Se reutiliza el bucket privado de releases de esta cuenta con cifrado SSE-S3 y caducidad de un día.
2. La plantilla `infra/github-release.yaml` prepara el rol OIDC de GitHub y los permisos de lectura de artefactos y escritura de evidencia del rol existente de la instancia. Sus parámetros identifican instancia, rol y bucket. Si la cuenta aún carece del proveedor OIDC de GitHub, usar `CreateGitHubProvider=true`. El rol confía en el identificador de este repositorio y la rama `main`; si la organización personaliza el subject OIDC, verificar ese valor antes de aplicar la plantilla. El alta del stack requiere `CAPABILITY_IAM`. [OIDC de GitHub en AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)
3. En **Settings → Secrets and variables → Actions → Variables**, configurar `AWS_DEPLOY_ROLE_ARN` con la salida `DeploymentRoleArn`, `EC2_INSTANCE_ID` con la instancia de la billetera y `RELEASE_BUCKET` con el nombre del bucket. `AWS_REGION` toma `us-east-1` por defecto. Se conservan los secretos existentes `EC2_HOST` para la comprobación pública y `ORQUESTADOR_TOKEN` para el aviso final.
4. En cada intento el prefijo privado es `releases/ci/<run>-<intento>/`. Actions recoge los informes incluso al recibir un rechazo de SSM. El resumen del job guarda el ID de cada comando para distinguir un fallo de conectividad de un bloqueo de la política. [Estados de Run Command](https://docs.aws.amazon.com/systems-manager/latest/userguide/monitor-commands.html)

### Instancia de demostración

La plantilla `infra/verification-demo.yaml` crea una EC2 Amazon Linux 2023 con acceso entrante cerrado, un bucket privado con caducidad de siete días y un rol OIDC limitado a la rama de verificación. Configura las salidas `InstanceId`, `ReleaseBucket` y `RoleArn` como variables de Actions `DEMO_EC2_INSTANCE_ID`, `DEMO_RELEASE_BUCKET` y `DEMO_AWS_ROLE_ARN`. La instancia debe estar encendida y disponible en Systems Manager antes de iniciar el ensayo. Los reportes de imágenes se conservan en Actions durante 30 días.
