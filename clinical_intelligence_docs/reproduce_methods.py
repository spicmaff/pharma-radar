#!/usr/bin/env python3
"""Independent numerical validation only; ALL generated observations are artificial.

Run from any directory with the isolated interpreter:
  python clinical_intelligence_docs/reproduce_methods.py --output /own/results/methods

No retrieval, no API, no clinical score, no system service/database access.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import sys
import time
import warnings

STAGE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(STAGE))
import clinical_statistics as cs


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",required=True)
    args=parser.parse_args()
    output=Path(args.output).resolve()
    output.mkdir(parents=True,exist_ok=True)
    lib=cs._scipy()
    if lib is None:
        raise SystemExit("Install requirements-clinical.txt ONLY in the isolated environment.")
    np,stats,integrate=lib["np"],lib["stats"],lib["integrate"]
    started=time.perf_counter()
    meta_gates=dict(independent_studies=True,same_endpoint=True,same_population=True,
                    same_estimand=True,same_comparison=True,same_timeframe=True,orientation_aligned=True)
    surv_gates=dict(independent_censoring=True,common_time_origin=True,
                    independent_observations=True,event_codes_complete=True)

    # Exact repeated-sampling coverage, summing binomial probabilities rather
    # than claiming Monte Carlo frequencies are clinical validation.
    coverage=[]
    for n in (5,20,50):
        intervals=[cs.binary_single(x,n)["estimates"] for x in range(n+1)]
        for p in (.01,.05,.1,.3,.5,.7,.9,.95,.99):
            probabilities=stats.binom.pmf(np.arange(n+1),n,p)
            row={"n":n,"true_probability":p}
            for label,key in (("wilson","proportion"),("clopper_pearson","exact_proportion")):
                covered=[entry[key]["ci"][0]-1e-14<=p<=entry[key]["ci"][1]+1e-14 for entry in intervals]
                widths=[entry[key]["ci"][1]-entry[key]["ci"][0] for entry in intervals]
                row[label+"_coverage"]=float(probabilities@np.array(covered))
                row[label+"_expected_width"]=float(probabilities@np.array(widths))
            coverage.append(row)
    cp_min=min(x["clopper_pearson_coverage"] for x in coverage)
    assert cp_min>=.95-1e-12

    # Independent implementation oracle: SciPy's KM/Greenwood, with censoring,
    # ties and varying samples. The generated population is purely synthetic.
    max_km_error=max_ci_error=0.
    km_comparisons=ci_comparisons=0
    for seed in range(20):
        rng=np.random.default_rng(seed)
        event_time=rng.exponential(10,40)
        censor_time=rng.exponential(15,40)
        observed=np.round(np.minimum(event_time,censor_time),1)
        event=(event_time<=censor_time).astype(int)
        horizons=sorted(set(observed.tolist()))
        ours=cs.survival(observed.tolist(),event.tolist(),horizons=horizons,
                         tau=max(horizons),assumptions=surv_gates)
        reference=stats.ecdf(stats.CensoredData(uncensored=observed[event==1],
                                                right=observed[event==0])).sf
        with warnings.catch_warnings():
            warnings.simplefilter("ignore",RuntimeWarning)
            ref_ci=reference.confidence_interval(method="log-log")
        for point in ours["estimates"]["landmarks"]:
            t=point["time"]
            max_km_error=max(max_km_error,abs(point["survival"]-float(reference.evaluate(t))))
            km_comparisons+=1
            if point["ci"] is not None:
                low,high=float(ref_ci.low.evaluate(t)),float(ref_ci.high.evaluate(t))
                if np.isfinite(low) and np.isfinite(high):
                    max_ci_error=max(max_ci_error,abs(low-point["ci"][0]),abs(high-point["ci"][1]))
                    ci_comparisons+=1
    assert max_km_error<1e-12 and max_ci_error<1e-10

    # Aalen-Johansen has an independent complete-followup identity: CIF_j(t)
    # equals the empirical fraction experiencing cause j by t.
    aj_error=0.
    aj_comparisons=0
    for seed in range(30):
        rng=np.random.default_rng(seed+100)
        t=rng.integers(1,21,80)
        e=rng.integers(1,4,80)
        result=cs.competing_risks(t.tolist(),e.tolist(),event_of_interest=2,
                                  horizons=list(range(1,int(max(t))+1)),assumptions=surv_gates)
        for point in result["estimates"]["landmarks"]:
            truth=float(np.mean((t<=point["time"]) & (e==2)))
            aj_error=max(aj_error,abs(truth-point["cumulative_incidence"]))
            aj_comparisons+=1
    assert aj_error<1e-12

    # Independent 2D posterior integration. It directly evaluates p(y|mu,tau)
    # * p(mu)*p(tau), without using the module's analytic conditional posterior.
    y=np.array([-.8,-.4,.15,.55])
    se=np.array([.15,.2,.3,.25])
    study_rows=[dict(study_id="artificial_"+str(i),effect=float(v),
                     standard_error=float(s),metric="logHR") for i,(v,s) in enumerate(zip(y,se))]
    model=cs.bayesian_meta_analysis(study_rows,comparability=meta_gates,
                                   mu_prior={"mean":.1,"sd":1.5},tau_prior_scale=.5)
    assert model["status"]=="calculated",model

    def grid_oracle(n_mu,n_tau):
        mu=np.linspace(-5,5,n_mu)
        tau=np.linspace(0,4,n_tau)
        log_joint=-.5*((mu[None,:]-.1)/1.5)**2-.5*(tau[:,None]/.5)**2
        for obs,err in zip(y,se):
            variance=err*err+tau[:,None]**2
            log_joint=log_joint-.5*(np.log(variance)+(obs-mu[None,:])**2/variance)
        joint=np.exp(log_joint-log_joint.max())
        p_mu=integrate.simpson(joint,x=tau,axis=0)
        p_tau=integrate.simpson(joint,x=mu,axis=1)
        normalization=integrate.simpson(p_mu,x=mu)
        mean=float(integrate.simpson(p_mu*mu,x=mu)/normalization)
        variance=float(integrate.simpson(p_mu*(mu-mean)**2,x=mu)/normalization)
        return dict(mu_mean=mean,mu_sd=variance**.5,
                    tau_mean=float(integrate.simpson(p_tau*tau,x=tau)/normalization))
    coarse=grid_oracle(801,601)
    fine=grid_oracle(1601,1201)
    errors={key:abs(fine[key]-model["posterior"][key]) for key in fine}
    refinement={key:abs(fine[key]-coarse[key]) for key in fine}
    assert max(errors.values())<1e-5
    assert max(refinement.values())<1e-5

    sensitivity=[]
    for scale in (.25,.5,1.):
        result=cs.bayesian_meta_analysis(study_rows,comparability=meta_gates,
                                         mu_prior={"mean":.1,"sd":1.5},tau_prior_scale=scale)
        assert result["status"]=="calculated",result
        sensitivity.append(dict(tau_prior_scale=scale,posterior=result["posterior"],
                                predictive=result["predictive"]))
    analytic=cs.meta_analysis([dict(study_id="artificial_"+str(i),effect=v,standard_error=.1,
                                      metric="logHR") for i,v in enumerate((.2,.5,.8))],
                              comparability=meta_gates)
    assert abs(analytic["heterogeneity"]["tau_squared"]-.08)<1e-7

    report=dict(
        schema="clinical-methods-validation/1",
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        evidence_class="artificial_numerical_validation_NOT_clinical_evidence",
        data_origin="All generated observations and effect sizes are artificial mathematical test inputs.",
        versions=dict(python=platform.python_version(),**lib["versions"]),
        code_sha256=hashlib.sha256((STAGE/"clinical_statistics.py").read_bytes()).hexdigest(),
        tests_sha256=hashlib.sha256((STAGE/"test_clinical_statistics.py").read_bytes()).hexdigest(),
        binomial=dict(exact_repeated_sampling_coverage=coverage,
                      minimum_clopper_pearson_coverage=cp_min,
                      minimum_wilson_coverage=min(x["wilson_coverage"] for x in coverage),
                      interpretation="Finite grid does not certify coverage for all n,p; Wilson is approximate."),
        kaplan_meier=dict(oracle="scipy.stats.ecdf + exponential Greenwood",
                          synthetic_datasets=20,point_comparisons=km_comparisons,
                          ci_comparisons=ci_comparisons,max_probability_error=max_km_error,
                          max_ci_error=max_ci_error),
        aalen_johansen=dict(oracle="complete-followup empirical cause-specific event fraction",
                           synthetic_datasets=30,comparisons=aj_comparisons,max_error=aj_error),
        bayesian_hierarchical=dict(input=dict(effects=y.tolist(),standard_errors=se.tolist()),
            independent_2d_grid=dict(coarse_dimensions=[801,601],fine_dimensions=[1601,1201],
                                     fine_result=fine,refinement_change=refinement,
                                     absolute_difference_from_module=errors),
            analytic_marginalization_result=model,prior_sensitivity=sensitivity),
        reml_equal_variance_check=dict(analytic_tau_squared=.08,computed=analytic),
        all_numerical_gates_passed=True,
        elapsed_seconds=time.perf_counter()-started,
        limitations=[
            "Numerical correctness is not prospective clinical validation, calibration, transportability, or evidence of drug benefit.",
            "No trial-success prediction, causal estimator, QSP model, random-effects NMA or clinical ranking is validated by these checks.",
            "No real patient observations or confidential project data were retrieved or sent externally."])
    (output/"numerical_validation.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    print(json.dumps({key:report[key] for key in ("schema","all_numerical_gates_passed","elapsed_seconds")}))
    print("minimum Wilson grid coverage:",report["binomial"]["minimum_wilson_coverage"])
    print("minimum exact grid coverage:",cp_min)
    print("KM max probability / CI error:",max_km_error,max_ci_error)
    print("AJ max error:",aj_error)
    print("Bayesian independent grid errors:",errors)


if __name__=="__main__":
    main()
