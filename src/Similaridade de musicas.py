"""Entrada do projeto: inicia o backend e o site local de similaridade musical."""
if __package__:
    from .web.server import main
else:
    from web.server import main

if __name__ == '__main__':
    main()
