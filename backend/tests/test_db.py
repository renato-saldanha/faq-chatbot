from app.db import engine


def test_engine_esconde_os_parametros_das_consultas_nos_erros() -> None:
    # Regra 4: o texto de um erro do SQLAlchemy vai para o log e traria o hash do IP e as perguntas dos visitantes
    assert engine.sync_engine.hide_parameters is True
