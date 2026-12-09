"""Render the same immutable report tables to two local formats."""
import io
import os
from datetime import date
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.exports.xlsx import MISSING, _put_number, _put_text

BLUE = '234E84'
WASH = 'EBF2FA'


def excel(report):
    wb = Workbook()
    wb.remove(wb.active)
    wb.properties.title = report.title
    for section in report.sections:
        ws = wb.create_sheet(section.name)
        ws.sheet_view.showGridLines = False
        for col, title in enumerate(section.columns, 1):
            cell = ws.cell(1, col, title)
            cell.fill = PatternFill('solid', fgColor=BLUE)
            cell.font = Font(color='FFFFFF', bold=True)
        widths = [len(x)*2+3 for x in section.columns]
        for row, values in enumerate(section.rows, 2):
            for col, v in enumerate(values, 1):
                if isinstance(v, Decimal):
                    _put_number(ws,row,col,str(v))
                elif isinstance(v, (int,date)):
                    cell = ws.cell(row,col,v)
                    if isinstance(v,date):
                        cell.number_format='yyyy-mm-dd'
                else:
                    cell = _put_text(ws,row,col,None if v is None else str(v))
                    cell.alignment=Alignment(vertical='center',wrap_text=True)
                widths[col-1] = max(widths[col-1],len(str(v))*1.6+4)
        for i,width in enumerate(widths,1):
            ws.column_dimensions[get_column_letter(i)].width=min(68,max(width,12))
        ws.freeze_panes='A2'
        ws.auto_filter.ref=ws.dimensions
        ws.print_title_rows='1:1'
        for idx, header in enumerate(section.columns,1):
            if header in ('구매 필요량','판정'):
                col=get_column_letter(idx)
                for op,formula in ([('greaterThan','0')] if header=='구매 필요량' else [('equal','"위반"'),('equal','"실행 불가"')]):
                    ws.conditional_formatting.add(f'{col}2:{col}{max(ws.max_row,2)}',
                        CellIsRule(operator=op,formula=[formula],fill=PatternFill('solid',fgColor='FCE1D9')))
        if section.name=='실적과 예측 추이':
            chart=LineChart()
            chart.title=f'{report.chart_product} 실적과 수요 전망'
            chart.y_axis.title=report.chart_unit
            chart.add_data(Reference(ws,min_col=2,max_col=5,min_row=1,max_row=ws.max_row),titles_from_data=True)
            chart.set_categories(Reference(ws,min_col=1,min_row=2,max_row=ws.max_row))
            # Empty cells in this chart represent non-overlapping actual and forecast periods.
            for row in ws.iter_rows(min_row=2,min_col=2,max_col=5):
                for cell in row:
                    if cell.value == MISSING:
                        cell.value=None
            ws.add_chart(chart,'G2')
    out=io.BytesIO()
    wb.save(out)
    return out.getvalue()


def report_font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from app.config import get_settings
    configured=get_settings().report_korean_font
    candidates=[Path(configured)] if configured else [
        Path(os.getenv('WINDIR','C:/Windows'))/'Fonts/malgun.ttf',
        Path('/usr/share/fonts/truetype/nanum/NanumGothic.ttf')]
    for path in candidates:
        if path.is_file():
            if 'ReportKorean' not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont('ReportKorean',str(path)))
            return 'ReportKorean'
    raise FileNotFoundError('서버의 REPORT_KOREAN_FONT에 한글 TrueType 글꼴 경로를 설정하세요.')


def trend(report, section, font):
    from reportlab.graphics.shapes import Drawing, Line, PolyLine, String, Circle
    from reportlab.lib import colors
    d=Drawing(490,140)
    rows=section.rows
    values=[float(v) for row in rows for v in row[1:] if v is not None]
    high=max([1,*values])
    low=min([0,*values])
    d.add(String(10,125,f'{report.chart_product} · {report.chart_unit}',fontName=font,fontSize=9))
    d.add(Line(40,22,473,22,strokeColor=colors.lightgrey))
    for y,value in [(22,low),(103,high)]:
        d.add(String(2,y,f'{value:,.0f}',fontName=font,fontSize=7))
    for i,(label,color) in enumerate(zip(section.columns[1:],['#28415E','#2673BC','#D26E32','#54853A']),1):
        points=[]
        for j,row in enumerate(rows):
            v=row[i]
            if v is not None:
                x=40+433*j/max(1,len(rows)-1)
                y=22+81*(float(v)-low)/(high-low)
                points.extend((x,y))
                d.add(Circle(x,y,1.3,fillColor=colors.HexColor(color),strokeColor=None))
            elif points:
                if len(points)>=4:
                    d.add(PolyLine(points,strokeColor=colors.HexColor(color)))
                points=[]
        if len(points)>=4:
            d.add(PolyLine(points,strokeColor=colors.HexColor(color)))
        d.add(String(135+i*65,125,label,fontName=font,fontSize=8,fillColor=colors.HexColor(color)))
    for x,row in [(40,rows[0]),(445,rows[-1])]:
        d.add(String(x,8,row[0],fontName=font,fontSize=8))
    return d


def pdf(report):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, LongTable, TableStyle
    font=report_font()
    out=io.BytesIO()
    doc=SimpleDocTemplate(out,pagesize=A4,leftMargin=34,rightMargin=34,topMargin=42,bottomMargin=44,title=report.title)
    cell=ParagraphStyle('cell',fontName=font,fontSize=8,leading=11,wordWrap='CJK')
    heading=ParagraphStyle('section',parent=cell,fontSize=13,leading=19,textColor=colors.HexColor('#'+BLUE),keepWithNext=True,spaceBefore=10,spaceAfter=5)
    columns=ParagraphStyle('columns',parent=cell,textColor=colors.white)
    def para(v,style=cell):
        text=MISSING if v is None else format(v,',f') if isinstance(v,Decimal) else str(v)
        return Paragraph(escape(text).replace('\n','<br/>'),style)
    story=[Paragraph(report.title,ParagraphStyle('title',parent=heading,fontSize=22,leading=30)),
           para('저장 결과 검토용 · 기준 '+report.as_of),Spacer(1,8)]
    for s in report.sections:
        story.append(para(s.name,heading))
        if s.name=='실적과 예측 추이':
            story.append(trend(report,s,font))
        if not s.rows:
            story.append(para('해당 항목 없음'))
            continue
        data=[[para(t,columns) for t in s.columns]]+[[para(v) for v in row] for row in s.rows]
        weights=[max(8,min(44,max(len(str(row[i])) for row in s.rows)),len(name)*1.5) for i,name in enumerate(s.columns)]
        widths=[(doc.width-12)*w/sum(weights) for w in weights]
        table=LongTable(data,colWidths=widths,repeatRows=1,splitByRow=1,splitInRow=1,hAlign='LEFT')
        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#'+BLUE)),
              ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#'+WASH)]),
              ('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),4),('RIGHTPADDING',(0,0),(-1,-1),4)]))
        story.append(table)
    def footer(canvas,document):
        canvas.setFont(font,8)
        canvas.drawString(34,22,f'충파모   |   생성 {report.generated:%Y-%m-%d} UTC   |   기준 {report.as_of}')
        canvas.drawRightString(A4[0]-34,22,f'{document.page} 페이지')
    doc.build(story,onFirstPage=footer,onLaterPages=footer)
    return out.getvalue()
