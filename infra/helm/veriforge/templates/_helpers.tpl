{{/*
Expand the name of the chart.
*/}}
{{- define "veriforge.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Fully qualified app name: release + chart, truncated to the DNS label limit.
*/}}
{{- define "veriforge.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Chart label.
*/}}
{{- define "veriforge.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels.
*/}}
{{- define "veriforge.labels" -}}
helm.sh/chart: {{ include "veriforge.chart" . }}
{{ include "veriforge.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels.
*/}}
{{- define "veriforge.selectorLabels" -}}
app.kubernetes.io/name: {{ include "veriforge.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Shared environment: VF_HOME pinned to the PVC mount + values.env + extraEnvFrom.
*/}}
{{- define "veriforge.env" -}}
- name: VF_HOME
  value: /data
- name: VF_HOST
  value: "0.0.0.0"
- name: VF_PORT
  value: {{ .Values.api.service.port | quote }}
{{- range $key, $value := .Values.env }}
- name: {{ $key }}
  value: {{ $value | quote }}
{{- end }}
{{- with .Values.extraEnvFrom }}
envFrom:
{{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{/*
Shared volume mounts (JSONL persistence).
*/}}
{{- define "veriforge.volumeMounts" -}}
{{- if .Values.persistence.enabled }}
- name: data
  mountPath: /data
{{- end }}
{{- end }}

{{- define "veriforge.volumes" -}}
{{- if .Values.persistence.enabled }}
- name: data
  persistentVolumeClaim:
    claimName: {{ include "veriforge.fullname" . }}-data
{{- else }}
- name: data
  emptyDir: {}
{{- end }}
{{- end }}
