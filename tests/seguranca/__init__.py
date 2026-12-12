"""Suíte independente de validação de segurança, falhas, permissões e reversão.

Mantida de forma independente para o Ciclo 1 (somente leitura) e preparada
para a 2ª rodada pós-integração (adaptador Linux, painel GNOME e empacotamento
reversível em área de usuário).

Nenhuma função deste pacote escreve em /sys, /usr ou /usr/local.
"""
