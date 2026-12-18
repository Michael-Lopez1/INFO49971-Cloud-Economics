import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
from config import FLOCI_ENDPOINT,AWS_REGION,AWS_ACCESS_KEY,AWS_SECRET_KEY,BUDGET_FILE
from pricing_client import FlociPricingClient
from pricing_explorer import render_pricing
from ec2_builder import render_builder
from cost_explorer import render_cost_explorer
from cost_allocation import render_allocation
from workload_simulator import render_workload
from optimizer import render_optimizer
from budget_manager import render_budgets
from management_report import render_report
from billing import DEMO, USAGE
from data_store import (ensure_files,load_usage,save_usage,
                        load_json,save_json,USAGE_COLUMNS)

st.set_page_config(page_title="Floci FinOps Explorer",page_icon="💸",layout="wide")
ensure_files()
st.title("💸 Floci FinOps Explorer")

def client():
    return FlociPricingClient(st.session_state.get("endpoint",FLOCI_ENDPOINT),
        st.session_state.get("region",AWS_REGION),st.session_state.get("access",AWS_ACCESS_KEY),
        st.session_state.get("secret",AWS_SECRET_KEY))
def money(x): return f"${float(x):,.2f}"
def month_period(df):
    if df.empty: return df
    now=pd.Timestamp.today()
    return df[(df.date.dt.year==now.year)&(df.date.dt.month==now.month)]
def bar(df,dim,title):
    if df.empty: st.info("No matching data."); return
    g=df.groupby(dim,dropna=False,as_index=False).estimated_cost.sum().sort_values("estimated_cost",ascending=False)
    st.plotly_chart(px.bar(g,x=dim,y="estimated_cost",title=title),use_container_width=True)
def date_filter(df,key):
    if df.empty: return df
    lo,hi=df.date.min().date(),df.date.max().date()
    val=st.date_input("Date range",value=(lo,hi),key=key)
    if isinstance(val,tuple) and len(val)==2: return df[(df.date.dt.date>=val[0])&(df.date.dt.date<=val[1])]
    return df

with st.sidebar:
    st.header("FinOps workspace")
    page=st.radio("Modules",["Executive overview","Cost Explorer","Pricing catalog","Builder & Estimator",
        "Workload Simulator","Usage & tagging","Cost allocation","Forecast & anomalies","Optimization recommendations",
        "Budgets & alerts","Settings"])
    if page != "Executive overview":
        st.divider()
        st.caption("All spend values are estimates from modeled usage × price.")

if page != "Executive overview":
    st.caption("Cost Explorer-inspired FinOps learning platform • Floci Pricing API • Estimated USD costs")

df=load_usage()
if page=="Builder & Estimator":
    render_builder(client)

elif page=="Workload Simulator":
    render_workload(client)

elif page=="Settings":
    st.subheader("Floci connection")
    with st.form("conn"):
        endpoint=st.text_input("Floci endpoint",st.session_state.get("endpoint",FLOCI_ENDPOINT))
        region=st.text_input("Signing region",st.session_state.get("region",AWS_REGION))
        access=st.text_input("Access key",st.session_state.get("access",AWS_ACCESS_KEY))
        secret=st.text_input("Secret key",st.session_state.get("secret",AWS_SECRET_KEY),type="password")
        if st.form_submit_button("Save settings"):
            st.session_state.update(endpoint=endpoint,region=region,access=access,secret=secret)
            st.success("Settings saved for this session.")
    if st.button("Test Pricing API connection"):
        try:
            r=client().test_connection()
            st.success(f"Connected. Test returned {len(r.get('Services',[]))} services.")
            st.json(r)
        except Exception as e: st.error(f"Connection failed: {e}")
    st.warning("This is a local estimate platform. It does not read actual AWS CUR, invoices, or Cost Explorer account data.")

elif page=="Pricing catalog":
    render_pricing(client)

elif page=="Usage & tagging":
    st.subheader("Usage, resources and allocation tags")
    st.write("Each row is a modeled resource/usage line. Use tags to allocate spend to teams, projects and environments.")
    editable=df.drop(columns=["estimated_cost"])
    upload=st.file_uploader("Import usage CSV",type="csv")
    if upload:
        try:
            imp=pd.read_csv(upload)
            missing=[c for c in USAGE_COLUMNS if c not in imp.columns]
            if missing: st.error("Missing columns: "+", ".join(missing))
            else: editable=imp[USAGE_COLUMNS]
        except Exception as e: st.error(str(e))
    edited=st.data_editor(editable,num_rows="dynamic",use_container_width=True,
        column_config={"date":st.column_config.DateColumn("Usage date"),
        "quantity":st.column_config.NumberColumn("Quantity",min_value=0.0),
        "unit_price":st.column_config.NumberColumn("Unit price USD",min_value=0.0,format="%.8f"),
        "scenario":st.column_config.SelectboxColumn("Scenario",options=["Baseline","Right-sized","Growth","Custom"])})
    if st.button("Save usage and tags",type="primary"):
        save_usage(edited); st.success("Usage rows saved.")
    st.download_button("Download usage CSV",edited.to_csv(index=False),"usage.csv","text/csv")
    st.info("Ensure quantity and unit price use matching units. A zero rate means missing/unverified pricing, not free usage.")

elif page=="Executive overview":
    source = st.radio("Data source", [DEMO, USAGE], horizontal=True, label_visibility="collapsed")
    if source == DEMO:
        render_report()
        st.stop()
    st.subheader("Executive cost overview")
    view=date_filter(df,"overview_dates")
    total=view.estimated_cost.sum() if not view.empty else 0
    days=max(1,(view.date.max()-view.date.min()).days+1) if not view.empty else 1
    monthly=total/days*30.4375
    m=month_period(df).estimated_cost.sum()
    a,b,c,d=st.columns(4)
    a.metric("Selected-period estimate",money(total))
    b.metric("Current-month modeled spend",money(m))
    c.metric("Monthly run rate",money(monthly))
    d.metric("Annualized run rate",money(monthly*12))
    if not view.empty and (view.unit_price==0).any():
        st.warning(f"{int((view.unit_price==0).sum())} rows have unverified zero rates.")
    x,y=st.columns(2)
    with x: bar(view,"service","Cost by service")
    with y: bar(view,"region","Cost by region")
    if not view.empty:
        daily=view.groupby(view.date.dt.date,as_index=False).estimated_cost.sum()
        daily.columns=["date","cost"]
        st.plotly_chart(px.area(daily,x="date",y="cost",title="Daily estimated spend"),use_container_width=True)
        st.subheader("Largest cost contributors")
        st.dataframe(view.groupby(["resource_id","service","description"],as_index=False).estimated_cost.sum().sort_values("estimated_cost",ascending=False).head(10),use_container_width=True)

elif page=="Cost Explorer":
    render_cost_explorer(df)

elif page=="Cost allocation":
    st.subheader("Cost allocation")
    source = st.selectbox("Data source", ["Simulated demo", "Modeled usage.csv"], key="allocation_source")
    if source == "Simulated demo":
        render_allocation()
    else:
        st.write("Allocate modeled infrastructure costs to teams, projects, environments and owners.")
        dim=st.selectbox("Allocation dimension",["team","project","environment","owner","region","service"])
        if df.empty: st.info("No usage records."); st.stop()
        total=df.estimated_cost.sum()
        alloc=df.groupby(dim,dropna=False,as_index=False).estimated_cost.sum()
        alloc["share_pct"]=np.where(total>0,alloc.estimated_cost/total*100,0)
        alloc=alloc.sort_values("estimated_cost",ascending=False)
        a,b=st.columns(2)
        with a: st.plotly_chart(px.pie(alloc,names=dim,values="estimated_cost",hole=.42,title=f"Cost allocation by {dim}"),use_container_width=True)
        with b: st.plotly_chart(px.bar(alloc,x=dim,y="estimated_cost",title=f"Showback by {dim}"),use_container_width=True)
        st.dataframe(alloc,use_container_width=True)
        st.download_button("Export allocation report",alloc.to_csv(index=False),"cost_allocation.csv","text/csv")
        st.caption("Unallocated and Unassigned values indicate missing allocation metadata.")

elif page=="Forecast & anomalies":
    st.subheader("Cost forecasting and anomaly detection")
    daily=df.groupby(df.date.dt.floor("D"),as_index=False).estimated_cost.sum().rename(columns={"date":"day"})
    if len(daily)<3:
        st.info("At least three distinct usage dates are needed. Add historical dates to the usage CSV to enable forecasting.")
    else:
        daily=daily.sort_values("day")
        daily["day_num"]=(daily.day-daily.day.min()).dt.days
        slope,intercept=np.polyfit(daily.day_num,daily.estimated_cost,1)
        horizon=st.slider("Forecast horizon (days)",7,90,30)
        future_num=np.arange(daily.day_num.max()+1,daily.day_num.max()+horizon+1)
        pred=np.maximum(0,slope*future_num+intercept)
        future=pd.DataFrame({"day":daily.day.min()+pd.to_timedelta(future_num,unit="D"),"estimated_cost":pred,"series":"Forecast"})
        hist=daily[["day","estimated_cost"]].copy(); hist["series"]="Historical"
        combined=pd.concat([hist,future],ignore_index=True)
        st.plotly_chart(px.line(combined,x="day",y="estimated_cost",color="series",markers=True,title="Linear daily cost forecast"),use_container_width=True)
        st.metric(f"Forecast total for next {horizon} days",money(pred.sum()))
        st.caption("Forecast is a simple linear trend extrapolation, not an ML prediction or AWS bill forecast.")
    st.subheader("Potential spend anomalies")
    if len(daily)>=5:
        daily=daily.sort_values("day")
        med=daily.estimated_cost.median()
        mad=(daily.estimated_cost-med).abs().median()
        threshold=med+3*1.4826*mad if mad>0 else med*2
        anomalies=daily[daily.estimated_cost>threshold].copy()
        daily["threshold"]=threshold
        fig=px.line(daily,x="day",y="estimated_cost",title="Daily spend with anomaly threshold")
        fig.add_scatter(x=daily.day,y=daily.threshold,mode="lines",name="Threshold")
        st.plotly_chart(fig,use_container_width=True)
        if anomalies.empty: st.success("No potential anomalies detected using the current robust threshold.")
        else: st.warning(f"{len(anomalies)} potential anomaly day(s) detected.")
        st.dataframe(anomalies,use_container_width=True)
    else: st.info("Add at least five distinct usage dates for anomaly screening.")

elif page=="Optimization recommendations":
    st.subheader("Optimization recommendations")
    source = st.selectbox("Data source", ["Simulated demo", "Modeled usage.csv"], key="optimizer_source")
    if source == "Simulated demo":
        render_optimizer()
    else:
        st.write("Rule-based educational suggestions based on modeled usage and cost. Recommendations are hypotheses; validate workload performance and pricing before acting.")
        if df.empty: st.info("No usage records."); st.stop()
        rec=[]
        for _,r in df.iterrows():
            cost=float(r.estimated_cost)
            if float(r.unit_price)==0:
                rec.append({"resource":r.resource_id,"service":r.service,"finding":"Missing or unverified rate",
                    "action":"Retrieve the matching price dimension from Floci and verify unit compatibility.",
                    "potential_savings_usd":None,"confidence":"Data quality"})
            elif r.service.lower().find("ec2")>=0 and r.unit.lower() in ("hrs","hours","hour"):
                rec.append({"resource":r.resource_id,"service":r.service,"finding":"Compute hours are a major cost driver" if cost>0 else "No modeled compute cost",
                    "action":"Review schedule, instance size and utilization; test a 10–25% usage reduction scenario.",
                    "potential_savings_usd":round(cost*.15,4),"confidence":"Illustrative"})
            elif r.service.lower().find("s3")>=0:
                rec.append({"resource":r.resource_id,"service":r.service,"finding":"Object storage cost",
                    "action":"Review lifecycle policies, retention, storage class and abandoned objects.",
                    "potential_savings_usd":round(cost*.10,4),"confidence":"Illustrative"})
            elif "lambda" in r.service.lower():
                rec.append({"resource":r.resource_id,"service":r.service,"finding":"Serverless request/compute usage",
                    "action":"Review invocation volume, memory allocation, duration and repeated calls.",
                    "potential_savings_usd":round(cost*.08,4),"confidence":"Illustrative"})
        rdf=pd.DataFrame(rec)
        if rdf.empty: st.info("No rule matched the current services.")
        else:
            st.dataframe(rdf,use_container_width=True)
            quantified=rdf.potential_savings_usd.dropna().sum()
            st.metric("Illustrative savings opportunity",money(quantified))
            st.download_button("Export recommendations",rdf.to_csv(index=False),"optimization_recommendations.csv","text/csv")
        st.caption("Savings percentages are illustrative assumptions, not measured utilization or guaranteed savings.")

elif page=="Budgets & alerts":
    st.subheader("Budgets, thresholds and alerts")
    source = st.selectbox("Data source", ["Simulated demo", "Modeled usage.csv"], key="budget_source")
    if source == "Simulated demo":
        render_budgets()
    else:
        budget=load_json(BUDGET_FILE)
        with st.form("budget_config"):
            total=st.number_input("Monthly total budget (USD)",min_value=0.0,value=float(budget.get("monthly_total",250)),step=25.0)
            services=sorted(df.service.dropna().unique().tolist())
            service_limits={}
            for s in services:
                service_limits[s]=st.number_input(f"{s} monthly budget",min_value=0.0,value=float(budget.get("services",{}).get(s,0)),step=10.0,key="svc_"+s)
            teams=sorted(df.team.dropna().unique().tolist())
            team_limits={}
            for t in teams:
                team_limits[t]=st.number_input(f"{t} monthly budget",min_value=0.0,value=float(budget.get("teams",{}).get(t,0)),step=10.0,key="team_"+t)
            if st.form_submit_button("Save budget configuration"):
                save_json(BUDGET_FILE,{"monthly_total":total,
                    "services":{k:v for k,v in service_limits.items() if v>0},
                    "teams":{k:v for k,v in team_limits.items() if v>0}})
                budget=load_json(BUDGET_FILE); st.success("Budgets saved.")
        cur=month_period(df); spend=cur.estimated_cost.sum()
        cap=float(budget.get("monthly_total",250)); pct=spend/cap*100 if cap else 0
        a,b=st.columns(2); a.metric("Current-month modeled spend",money(spend)); b.metric("Budget utilization",f"{pct:.1f}%")
        st.progress(min(1,max(0,pct/100)))
        if cap and spend>cap: st.error("Total monthly budget exceeded.")
        elif cap and pct>=80: st.warning("At least 80% of total budget used.")
        else: st.success("Within total budget.")
        for dim,key in [("service","services"),("team","teams")]:
            rows=[]
            for name,limit in budget.get(key,{}).items():
                actual=cur.loc[cur[dim]==name,"estimated_cost"].sum()
                rows.append({"dimension":name,"spend":actual,"budget":limit,"utilization_pct":actual/limit*100 if limit else 0})
            if rows:
                st.markdown(f"**{dim.title()} budget checks**")
                st.dataframe(pd.DataFrame(rows),use_container_width=True)
        st.caption("Budget checks use the current month's modeled usage, not actual invoices.")
st.divider()
st.caption("Floci FinOps Explorer • Local pricing and modeled usage • Validate all rates, units, assumptions and recommendations.")
