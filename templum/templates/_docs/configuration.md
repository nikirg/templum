## Configuration

{% if kind != 'lib' %}* Settings are fields of `Config`; nothing else reads the env.
* Groups are nested models: `POSTGRES: PostgresConfig = PostgresConfig()` is read from `POSTGRES__DSN`.
{% else %}* A library reads no env. Its settings are models in the `config.py` of the integration or service they are of, such as `PortalConfig(BaseModel)`; the app fills them in and passes them to `__init__`.
{% endif %}* Secrets are `SecretStr`. A setting that must be given has no default: {% if kind != 'lib' %}`APP_AUTH_TOKEN: SecretStr = Field(default=...)`{% else %}`TOKEN: SecretStr`{% endif %}.
* Settings that may change while the app runs are passed as `CurrentSettings[PortalConfig]` (`from templum import CurrentSettings`), an async function called at each use. `fixed_settings(value)` makes one of a value.
