"""The connections to storages, one object of each for the whole app: the setup
creates and registers it and passes it to the services, which create their
repositories, queues and stores over it. Each module needs the extra of its name,
``templum[postgres]``."""
