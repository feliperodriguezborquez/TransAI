"""Catalog of Chilean IPSA and IGPA companies with Santiago Stock Exchange tickers, RUTs, and CMF metadata."""

from typing import Dict, List, TypedDict


class ChileanCompanyInfo(TypedDict):
    ticker: str
    name: str
    rut: str
    rut_dv: str
    cmf_entity_code: str
    cmf_market: str       # "V" (Valores / RVEMI) or "B" (Bancos / BANCO)
    cmf_entity_type: str  # "RVEMI" or "BANCO"
    index_group: str      # "IPSA" or "IGPA"
    sector: str
    currency: str         # Reporting currency in CMF EEFF (CLP or USD)
    default_watchlist: bool


IPSA_COMPANIES: List[ChileanCompanyInfo] = [
    # --- IPSA ---
    {
        "ticker": "FALABELLA.SN", "name": "Falabella S.A.", "rut": "90749000", "rut_dv": "9",
        "cmf_entity_code": "90749000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Retail", "currency": "CLP", "default_watchlist": True,
    },
    {
        "ticker": "SQM-B.SN", "name": "Sociedad Química y Minera de Chile S.A. (SQM)", "rut": "93007000", "rut_dv": "9",
        "cmf_entity_code": "93007000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Minería / Litio", "currency": "USD", "default_watchlist": True,
    },
    {
        "ticker": "CENCOSUD.SN", "name": "Cencosud S.A.", "rut": "93834000", "rut_dv": "5",
        "cmf_entity_code": "93834000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Retail", "currency": "CLP", "default_watchlist": True,
    },
    {
        "ticker": "CMPC.SN", "name": "Empresas CMPC S.A.", "rut": "90222000", "rut_dv": "3",
        "cmf_entity_code": "90222000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Forestal / Celulosa", "currency": "USD", "default_watchlist": True,
    },
    {
        "ticker": "COPEC.SN", "name": "Empresas Copec S.A.", "rut": "90690000", "rut_dv": "9",
        "cmf_entity_code": "90690000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Energía / Forestal", "currency": "USD", "default_watchlist": True,
    },
    {
        "ticker": "CHILE.SN", "name": "Banco de Chile", "rut": "97004000", "rut_dv": "5",
        "cmf_entity_code": "97004000", "cmf_market": "B", "cmf_entity_type": "BANCO",
        "index_group": "IPSA", "sector": "Bancos", "currency": "CLP", "default_watchlist": True,
    },
    {
        "ticker": "BSANTANDER.SN", "name": "Banco Santander-Chile", "rut": "97036000", "rut_dv": "K",
        "cmf_entity_code": "97036000", "cmf_market": "B", "cmf_entity_type": "BANCO",
        "index_group": "IPSA", "sector": "Bancos", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "BCI.SN", "name": "Banco de Crédito e Inversiones (BCI)", "rut": "97006000", "rut_dv": "6",
        "cmf_entity_code": "97006000", "cmf_market": "B", "cmf_entity_type": "BANCO",
        "index_group": "IPSA", "sector": "Bancos", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "ITAUCL.SN", "name": "Banco Itaú Chile", "rut": "97023000", "rut_dv": "9",
        "cmf_entity_code": "97023000", "cmf_market": "B", "cmf_entity_type": "BANCO",
        "index_group": "IPSA", "sector": "Bancos", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "CENCOMALLS.SN", "name": "Cenco Malls S.A.", "rut": "76105128", "rut_dv": "8",
        "cmf_entity_code": "76105128", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Inmobiliaria / Malls", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "ENELAM.SN", "name": "Enel Américas S.A.", "rut": "94271000", "rut_dv": "3",
        "cmf_entity_code": "94271000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Utilities / Energía", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "ENELCHILE.SN", "name": "Enel Chile S.A.", "rut": "76536353", "rut_dv": "5",
        "cmf_entity_code": "76536353", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Utilities / Energía", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "COLBUN.SN", "name": "Colbún S.A.", "rut": "96505760", "rut_dv": "9",
        "cmf_entity_code": "96505760", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Utilities / Energía", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "LTM.SN", "name": "LATAM Airlines Group S.A.", "rut": "89862200", "rut_dv": "2",
        "cmf_entity_code": "89862200", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Transporte / Aerolíneas", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "VAPORES.SN", "name": "Compañía Sud Americana de Vapores S.A. (CSAV)", "rut": "90160000", "rut_dv": "7",
        "cmf_entity_code": "90160000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Transporte / Naviero", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "CCU.SN", "name": "Compañía Cervecerías Unidas S.A. (CCU)", "rut": "90413000", "rut_dv": "1",
        "cmf_entity_code": "90413000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Consumo / Bebidas", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "ANDINA-B.SN", "name": "Embotelladora Andina S.A.", "rut": "91144000", "rut_dv": "8",
        "cmf_entity_code": "91144000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Consumo / Bebidas", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "CONCHATORO.SN", "name": "Viña Concha y Toro S.A.", "rut": "90227000", "rut_dv": "0",
        "cmf_entity_code": "90227000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Consumo / Vitivinícola", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "PARAUCO.SN", "name": "Parque Arauco S.A.", "rut": "94627000", "rut_dv": "8",
        "cmf_entity_code": "94627000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Inmobiliaria / Malls", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "MALLPLAZA.SN", "name": "Plaza S.A. (Mallplaza)", "rut": "96588810", "rut_dv": "1",
        "cmf_entity_code": "96588810", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Inmobiliaria / Malls", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "AGUAS-A.SN", "name": "Aguas Andinas S.A.", "rut": "61808000", "rut_dv": "5",
        "cmf_entity_code": "61808000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Utilities / Sanitaria", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "IAM.SN", "name": "Inversiones Aguas Metropolitanas S.A.", "rut": "96893820", "rut_dv": "7",
        "cmf_entity_code": "96893820", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Utilities / Sanitaria", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "CAP.SN", "name": "CAP S.A.", "rut": "91297000", "rut_dv": "0",
        "cmf_entity_code": "91297000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Minería / Acero", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "ENTEL.SN", "name": "Empresa Nacional de Telecomunicaciones S.A. (Entel)", "rut": "92580000", "rut_dv": "7",
        "cmf_entity_code": "92580000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Telecomunicaciones", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "SONDA.SN", "name": "SONDA S.A.", "rut": "83628100", "rut_dv": "4",
        "cmf_entity_code": "83628100", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Tecnología / TI", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "RIPLEY.SN", "name": "Ripley Corp S.A.", "rut": "99578880", "rut_dv": "K",
        "cmf_entity_code": "99578880", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Retail", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "SMU.SN", "name": "SMU S.A.", "rut": "76012672", "rut_dv": "1",
        "cmf_entity_code": "76012672", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Retail / Supermercados", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "QUINENCO.SN", "name": "Quiñenco S.A.", "rut": "91705000", "rut_dv": "7",
        "cmf_entity_code": "91705000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IPSA", "sector": "Holding / Conglomerado", "currency": "CLP", "default_watchlist": False,
    },
    # --- IGPA (No IPSA) ---
    {
        "ticker": "ECL.SN", "name": "ENGIE Energía Chile S.A.", "rut": "88006900", "rut_dv": "4",
        "cmf_entity_code": "88006900", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Utilities / Energía", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "ANTARCHILE.SN", "name": "AntarChile S.A.", "rut": "96566940", "rut_dv": "K",
        "cmf_entity_code": "96566940", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Holding / Conglomerado", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "ILC.SN", "name": "Inversiones La Construcción S.A. (ILC)", "rut": "96792430", "rut_dv": "K",
        "cmf_entity_code": "96792430", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Financiero / Salud", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "SECURITY.SN", "name": "Grupo Security S.A.", "rut": "96594720", "rut_dv": "5",
        "cmf_entity_code": "96594720", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Financiero / Holding", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "BICECORP.SN", "name": "BICECORP S.A.", "rut": "96537800", "rut_dv": "6",
        "cmf_entity_code": "96537800", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Financiero / Holding", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "SMSAAM.SN", "name": "Sociedad Matriz SAAM S.A.", "rut": "76174208", "rut_dv": "6",
        "cmf_entity_code": "76174208", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Transporte / Puertos", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "SK.SN", "name": "Sigdo Koppers S.A.", "rut": "96962000", "rut_dv": "6",
        "cmf_entity_code": "96962000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Industrial / Minería", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "SALFACORP.SN", "name": "SalfaCorp S.A.", "rut": "91502000", "rut_dv": "3",
        "cmf_entity_code": "91502000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Construcción / Inmobiliaria", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "BESALCO.SN", "name": "Besalco S.A.", "rut": "92434000", "rut_dv": "2",
        "cmf_entity_code": "92434000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Construcción / Inmobiliaria", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "SOCOVESA.SN", "name": "Empresas Socovesa S.A.", "rut": "92281000", "rut_dv": "1",
        "cmf_entity_code": "92281000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Construcción / Inmobiliaria", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "PAZ.SN", "name": "Paz Corp S.A.", "rut": "99562800", "rut_dv": "4",
        "cmf_entity_code": "99562800", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Construcción / Inmobiliaria", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "EMBONOR-B.SN", "name": "Coca-Cola Embonor S.A.", "rut": "93281000", "rut_dv": "K",
        "cmf_entity_code": "93281000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Consumo / Bebidas", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "WATTS.SN", "name": "Watt's S.A.", "rut": "84356900", "rut_dv": "5",
        "cmf_entity_code": "84356900", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Consumo / Alimentos", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "FORUS.SN", "name": "Forus S.A.", "rut": "93787000", "rut_dv": "0",
        "cmf_entity_code": "93787000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Retail / Vestuario", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "HITES.SN", "name": "Empresas Hites S.A.", "rut": "76060242", "rut_dv": "6",
        "cmf_entity_code": "76060242", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Retail", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "TRICOT.SN", "name": "Empresas Tricot S.A.", "rut": "76399546", "rut_dv": "1",
        "cmf_entity_code": "76399546", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Retail", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "LIPIGAS.SN", "name": "Empresas Lipigas S.A.", "rut": "76340928", "rut_dv": "7",
        "cmf_entity_code": "76340928", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Utilities / Gas", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "GASCO.SN", "name": "Empresas Gasco S.A.", "rut": "90665000", "rut_dv": "2",
        "cmf_entity_code": "90665000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Utilities / Gas", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "ENELGXCH.SN", "name": "Enel Generación Chile S.A.", "rut": "91081000", "rut_dv": "6",
        "cmf_entity_code": "91081000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Utilities / Energía", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "INVERCAP.SN", "name": "Invercap S.A.", "rut": "96605210", "rut_dv": "4",
        "cmf_entity_code": "96605210", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Holding / Minería", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "OROBLANCO.SN", "name": "Sociedad de Inversiones Oro Blanco S.A.", "rut": "96519360", "rut_dv": "K",
        "cmf_entity_code": "96519360", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Holding / Litio", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "ALMENDRAL.SN", "name": "Almendral S.A.", "rut": "96557260", "rut_dv": "0",
        "cmf_entity_code": "96557260", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Holding / Telecom", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "ZOFRI.SN", "name": "Zona Franca de Iquique S.A. (ZOFRI)", "rut": "96573600", "rut_dv": "K",
        "cmf_entity_code": "96573600", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Inmobiliaria / Logística", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "BLUMAR.SN", "name": "Blumar S.A.", "rut": "80860400", "rut_dv": "0",
        "cmf_entity_code": "80860400", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Acuicultura / Pesca", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "MOLYMET.SN", "name": "Molibdenos y Metales S.A. (Molymet)", "rut": "83938900", "rut_dv": "0",
        "cmf_entity_code": "83938900", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Minería / Metales", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "VSPT.SN", "name": "Viña San Pedro Tarapacá S.A.", "rut": "91041000", "rut_dv": "8",
        "cmf_entity_code": "91041000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Consumo / Vitivinícola", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "AESANDES.SN", "name": "AES Andes S.A.", "rut": "94272000", "rut_dv": "9",
        "cmf_entity_code": "94272000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Utilities / Energía", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "CAMANCHACA.SN", "name": "Compañía Pesquera Camanchaca S.A.", "rut": "93711000", "rut_dv": "6",
        "cmf_entity_code": "93711000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Acuicultura / Pesca", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "SALMOCAM.SN", "name": "Salmones Camanchaca S.A.", "rut": "76065596", "rut_dv": "1",
        "cmf_entity_code": "76065596", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Acuicultura / Pesca", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "MULTI-X.SN", "name": "Multi X S.A.", "rut": "76511530", "rut_dv": "2",
        "cmf_entity_code": "76511530", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Acuicultura / Pesca", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "CRISTALES.SN", "name": "Cristalerías de Chile S.A.", "rut": "90127000", "rut_dv": "7",
        "cmf_entity_code": "90127000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Industrial / Envases", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "MASISA.SN", "name": "Masisa S.A.", "rut": "96509660", "rut_dv": "4",
        "cmf_entity_code": "96509660", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Forestal / Industrial", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "MANQUEHUE.SN", "name": "Inmobiliaria Manquehue S.A.", "rut": "94389000", "rut_dv": "5",
        "cmf_entity_code": "94389000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Construcción / Inmobiliaria", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "INGEVEC.SN", "name": "Ingevec S.A.", "rut": "76105194", "rut_dv": "6",
        "cmf_entity_code": "76105194", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Construcción / Inmobiliaria", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "BANVIDA.SN", "name": "Banvida S.A.", "rut": "96597370", "rut_dv": "2",
        "cmf_entity_code": "96597370", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Financiero / Seguros", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "HABITAT.SN", "name": "AFP Habitat S.A.", "rut": "98000100", "rut_dv": "8",
        "cmf_entity_code": "98000100", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Financiero / AFP", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "PROVIDA.SN", "name": "AFP ProVida S.A.", "rut": "76265736", "rut_dv": "8",
        "cmf_entity_code": "76265736", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Financiero / AFP", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "NORTEGRAN.SN", "name": "Norte Grande S.A.", "rut": "96519350", "rut_dv": "2",
        "cmf_entity_code": "96519350", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Holding / Litio", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "CALICHERAA.SN", "name": "Sociedad de Inversiones Pampa Calichera S.A.", "rut": "96519370", "rut_dv": "7",
        "cmf_entity_code": "96519370", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Holding / Litio", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "PUCOBRE.SN", "name": "Sociedad Punta del Cobre S.A. (Pucobre)", "rut": "96566490", "rut_dv": "4",
        "cmf_entity_code": "96566490", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Minería / Cobre", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "CEMENTOS.SN", "name": "Cementos Bío Bío S.A.", "rut": "91753000", "rut_dv": "9",
        "cmf_entity_code": "91753000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Construcción / Materiales", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "CGE.SN", "name": "Compañía General de Electricidad S.A. (CGE)", "rut": "76411321", "rut_dv": "7",
        "cmf_entity_code": "76411321", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Utilities / Energía", "currency": "CLP", "default_watchlist": False,
    },
    {
        "ticker": "NAVIERA.SN", "name": "Naviera Chilena del Pacífico S.A.", "rut": "96528370", "rut_dv": "6",
        "cmf_entity_code": "96528370", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Transporte / Naviero", "currency": "USD", "default_watchlist": False,
    },
    {
        "ticker": "EISA.SN", "name": "Empresas Iansa S.A.", "rut": "91025000", "rut_dv": "0",
        "cmf_entity_code": "91025000", "cmf_market": "V", "cmf_entity_type": "RVEMI",
        "index_group": "IGPA", "sector": "Consumo / Alimentos", "currency": "USD", "default_watchlist": False,
    },
]

IPSA_BY_TICKER: Dict[str, ChileanCompanyInfo] = {c["ticker"]: c for c in IPSA_COMPANIES}
