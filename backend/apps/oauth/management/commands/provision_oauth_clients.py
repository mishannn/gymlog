from apps.oauth.management.commands.provision_clients import Command as ProvisionClientsCommand


class Command(ProvisionClientsCommand):
    help = ProvisionClientsCommand.help
