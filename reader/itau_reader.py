import csv
import re
from datetime import datetime


class ItauReader:
    _TICKERS_FILE = 'tickers.csv'
    _NEGOCIACOES_PATTERN = r'(BOVESPA|CETIP|B3 RV LIST.*|B3 RV LIST|B3 RV LISTADC|B3 RV LISTA V|B3 RV LISTA C)\n' \
                       r'(VISTA|FRACIONARIO)\n' \
                       r'(.+?)\n' \
                       r'(?:[@]*[#]*\n)?' \
                       r'([0-9.]+)\n' \
                       r'([0-9.]+,[0-9]{2})\n' \
                       r'([0-9.]+,[0-9]{2})\n' \
                       r'([CD])(?:\n|$)'

    _TICKER_PATTERN = r'([A-Z][A-Z][A-Z][A-Z][0-9]+)'
    _TAXA_LIQUIDACAO_PATTERN = r'(Taxa de liquidação|Taxa de liquidação/CCP)\n-?([0-9.]+,[0-9]{2})'
    _EMOLUMENTOS_PATTERN = r'(Emolumentos)\n-?([0-9.]+,[0-9]{2})'
    _IRRF_PATTERN = r'(I.R.R.F s/operações. Base).*\n([0-9.]+,[0-9]{2})'
    _VENDAS_PATTERN = r'(Vendas à Vista)\n([0-9.]+,[0-9]{2})'
    _COMPRAS_PATTERN = r'(Compras à Vista)\n([0-9.]+,[0-9]{2})'
    _TOTAL_OPERACOES_PATTERN = r'(Valor das operações)\n([0-9.]+,[0-9]{2})'

    # Cetip (CDB, LCI, LCA...): CETIP / C|V / VISTA / <descricao: nome, vencimento, taxa> / qtd / preco / valor / D|C
    # A descrição é multi-linha e o último "%" é seguido (espaço ou \n) pela quantidade.
    # Usado com re.DOTALL; o lookahead impede que o match atravesse para a próxima negociação.
    _CETIP_PATTERN = r'CETIP\n([CV])\nVISTA\n' \
                     r'((?:(?!CETIP\n).)+?)' \
                     r'%[ \n]([0-9.]+)\n' \
                     r'([0-9.]+,[0-9]{2})\n' \
                     r'([0-9.]+,[0-9]{2})\n' \
                     r'([CD])(?:\n|$)'
    _VENCIMENTO_PATTERN = r'[0-9]{2}/[0-9]{2}/[0-9]{4}'
    _TAXA_PATTERN = r'[0-9]+,[0-9]+'
    _LIQUIDO_CETIP_PATTERN = r'(Valor líquido das operações)\n([0-9.]+,[0-9]{2})'
    _DATA_PREGAO_PATTERN = r'Data Pregão[\s\S]*?([0-9]{2}/[0-9]{2}/[0-9]{4})'
    _CETIP_NOME_PATTERN = r'^(CDB|LCI|LCA|LC|LF|LFSN|CRI|CRA|DEB)\s+(.+?)\s+(CDI|IPCA|PRE|SELIC)\b'
    _TAXA_REGISTRO_PATTERN = r'(Taxa de Registro)\n-?([0-9.]+,[0-9]{2})'


    def __init__(self, raw_text):
        self._raw_text = raw_text
        self._result = {}
        self._ticker_dict = None
        self._new_tickers = {}

    def parse_quantity(self, value: str, cv='C') -> int:
        cleaned_str = self.clean_string(value).replace('.', '')
        value = abs(int(cleaned_str))
        return -value if cv.strip() == 'C' else value


    def parse_price(self, value: str) -> float:
        cleaned_str = self.clean_string(value).replace('.', '').replace(',', '.')
        value = abs(float(cleaned_str))
        return value

    def update_tickers_file(self):
        with open(self._TICKERS_FILE, 'a', newline='') as file:
            writer = csv.writer(file)
            for name, ticker in self._new_tickers.items():
                writer.writerow([name, ticker])

    def ask_user_for_ticker(self, operation) -> str:
        ticker = input("Digite o ticker da ação \033[1m" + operation + "\033[0m: ")
        self._ticker_dict[operation] = ticker
        self._new_tickers[operation] = ticker
        return ticker

    def get_ticker_dict(self) -> dict:
        if self._ticker_dict is None:
            self._ticker_dict = {}
            with open(self._TICKERS_FILE, mode='r') as file:
                reader = csv.reader(file)
                for row in reader:
                    self._ticker_dict[row[0]] = row[1]
        return self._ticker_dict

    @staticmethod
    def get_ticker_by_first_word(ticker_dict, value):
        ticker = ticker_dict.get(value)
        if ticker is not None:
            return ticker

        first_word_value = value.split()[0]
        if first_word_value == 'FII':
            return None

        for (key, value) in ticker_dict.items():
            first_word = key.split()[0]
            if first_word == first_word_value:
                return value
        return None

    def parse_ticker(self, value: str) -> str:
        matches = re.findall(self._TICKER_PATTERN, value)
        if len(matches) != 0:
            return matches[0]

        clean_value = value.replace(" EJ", "").replace(" EDJ", "")
        ticker_dict = self.get_ticker_dict()
        ticker = self.get_ticker_by_first_word(ticker_dict, clean_value)
        if ticker is not None:
            return ticker
        else:
            return self.ask_user_for_ticker(clean_value)

    @staticmethod
    def clean_string(value: str) -> str:
        return value.strip().replace('\n', '')

    def _find(self, pattern, default='0,00'):
        matches = re.findall(pattern, self._raw_text)
        return matches[0][1] if matches else default

    @staticmethod
    def _fmt_num(value: float, decimals=2) -> str:
        return f"{value:.{decimals}f}".replace('.', ',')

    def _fmt_taxa(self, indexador, taxa):
        if taxa is None:
            return ''
        n = f"{taxa:.6f}".rstrip('0').rstrip('.').replace('.', ',')
        if indexador == 'CDI':
            return f"{n}% do CDI"
        if indexador == 'IPCA':
            return f"IPCA + {n}%"
        if indexador == 'SELIC':
            return f"SELIC + {n}%"
        return f"{n}% a.a."

    def parse_cetip(self):
        """Lê negociações de renda fixa (CDB etc.) liquidadas na Cetip."""
        negocios = []
        for cv, desc, qtd, preco, valor, dc in re.findall(self._CETIP_PATTERN, self._raw_text, re.DOTALL):
            lines = [l.strip() for l in desc.split('\n') if l.strip()]
            name = lines[0]
            vencimento = re.search(self._VENCIMENTO_PATTERN, desc)
            taxas = re.findall(self._TAXA_PATTERN, desc)
            taxa = self.parse_price(taxas[-1]) if taxas else None

            m = re.match(self._CETIP_NOME_PATTERN, name)
            categoria, emissor, indexador = (m.group(1), m.group(2), m.group(3)) if m else (name.split()[0], name, 'PRE')

            negocios.append({
                'ticker': name + (' ' + vencimento.group(0) if vencimento else ''),
                'quantity': self.parse_quantity(qtd, cv=dc),
                'price': self.parse_price(preco),
                'valor': self.parse_price(valor),
                'taxa': taxa,
                'vencimento': vencimento.group(0) if vencimento else None,
                'mercado': 'CETIP',
                'classe': 'Renda Fixa',
                'categoria': categoria,
                'emissor': emissor,
                'indexador': indexador,
                'taxa_texto': self._fmt_taxa(indexador, taxa),
            })
        return negocios

    def parse(self):
        self.result = {
            'negocios': [],
            'liquidacao': self._find(self._TAXA_LIQUIDACAO_PATTERN),
            'data_pregao': (re.findall(self._DATA_PREGAO_PATTERN, self._raw_text) or [''])[0],
            'taxa_registro': self._find(self._TAXA_REGISTRO_PATTERN),
            'emolumentos': self._find(self._EMOLUMENTOS_PATTERN),
            'irrf': self._find(self._IRRF_PATTERN),
            'vendas': self.parse_price(self._find(self._VENDAS_PATTERN)),
            'compras': self.parse_price(self._find(self._COMPRAS_PATTERN)),
            'total_bovespa': self.parse_price(self._find(self._TOTAL_OPERACOES_PATTERN)),
            'total_cetip': self.parse_price(self._find(self._LIQUIDO_CETIP_PATTERN)),
        }
        # total da nota = Bovespa + Cetip
        self.result['total_operacoes'] = round(self.result['total_bovespa'] + self.result['total_cetip'], 2)

        total = 0.0
        for neg in re.findall(self._NEGOCIACOES_PATTERN, self._raw_text):
            quantity = self.parse_quantity(neg[3], cv=neg[6])
            price = self.parse_price(neg[4])
            self.result['negocios'].append(
                {
                    'ticker': self.parse_ticker(neg[2]),
                    'quantity': quantity,
                    'price': price,
                }
            )
            total += round(abs(quantity) * price, 2)

        for neg in self.parse_cetip():
            self.result['negocios'].append(neg)
            total += round(abs(neg['quantity']) * neg['price'], 2)

        self.result['total'] = round(total, 2)
        return self.result

    def print_renda_fixa(self, negocios):
        """Imprime separado por ponto e vírgula (;), na ordem das colunas da planilha."""
        print("\n" + ";".join(["Classe", "Categoria", "Emissor", "Taxa", "Aquisição", "Vencimento",
                                "Resgate", "Valor Aplicado", "Valor Líquido", "Prazo",
                                "Código do Produto", "Observações"]))
        aquisicao = self.result['data_pregao']
        for neg in negocios:
            prazo = ''
            if neg['vencimento'] and aquisicao:
                d1 = datetime.strptime(aquisicao, '%d/%m/%Y')
                d2 = datetime.strptime(neg['vencimento'], '%d/%m/%Y')
                prazo = str((d2 - d1).days)
            print(";".join([
                neg['classe'],
                neg['categoria'],
                neg['emissor'],
                neg['taxa_texto'],
                aquisicao,
                neg['vencimento'] or '',
                '',                                  # Resgate
                self._fmt_num(neg['valor']),         # Valor Aplicado
                self._fmt_num(neg['valor']),         # Valor Líquido (= aplicado na compra)
                prazo,
                '',                                  # Código do Produto
                '',                                  # Observações
            ]))

    def print_result(self):
        bolsa = [n for n in self.result['negocios'] if n.get('mercado') != 'CETIP']
        renda_fixa = [n for n in self.result['negocios'] if n.get('mercado') == 'CETIP']

        if bolsa:
            print("\nTicker\tQtd\tPreço")
            for neg in bolsa:
                print(neg['ticker'] + "\t" + str(neg['quantity']) + "\t" + str(neg['price']).replace('.', ","))

        if renda_fixa:
            self.print_renda_fixa(renda_fixa)

        print("\n\nTaxa de liquidação = R$ " + str(self.result['liquidacao']))
        print("Taxa de registro = R$ " + str(self.result['taxa_registro']))
        print("Emolumentos = R$ " + str(self.result['emolumentos']))
        print("IRRF = R$ " + str(self.result['irrf']))
        print("\n\nTotal compras = R$ " + str(self.result['compras']))
        print("Total vendas = R$ " + str(self.result['vendas']))

        print("\nTotal operações lidas = R$ " + str(self.result['total']))
        print("Total operações nota = R$ " + str(self.result['total_operacoes']))

        if abs(self.result['total'] - self.result['total_operacoes']) > 0.005:
            print("\n\n\033[1;31m--- Lista de negociações incompleta, necessário revisar itens lidos! ---\033[0m\n")
        else:
            print("\n\n\033[1;32m--- Lista de negociações lida com sucesso! ---\033[0m\n")

        if len(self._new_tickers) != 0:
            self.update_tickers_file()
            print("\033[1;34m--- Arquivo de tickers atualizado com " + str(
                len(self._new_tickers)) + " novos ativos! ---\033[0m\n")
