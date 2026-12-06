<!-- Copyright (C) 2026 Ejudge fork contributors. Modified by Artem Mirijanyan.
     Distributed under the GNU GPL, version 2 or any later version. -->
<template>
  <section v-if="run" class="ejudge-submission" :data-run-id="run.run_id" :data-user-id="run.user_id">
    <strong>{{ russian ? 'Посылка' : 'Submission' }} #{{ run.run_id }}</strong>
    <div>{{ run.user_name || run.login }}<span v-if="run.user_name && run.login"> ({{ run.login }})</span> · UID {{ run.user_id }}</div>
    <div>{{ russian ? 'Контест' : 'Contest' }} {{ ejudgeMetadata?.contest_id }} · {{ russian ? 'Задача' : 'Problem' }} {{ ejudgeMetadata?.problem }}</div>
    <div>{{ run.language }} · {{ run.status }}<span v-if="run.score >= 0"> · {{ russian ? 'Баллы' : 'Score' }}: {{ run.score }}</span></div>
    <a :href="run.source_url" target="_blank" rel="noopener noreferrer">{{ russian ? 'Открыть исходник в Ejudge' : 'Open source in Ejudge' }}</a>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ejudgeMetadata, getEjudgeSubmission } from '@/stores/ejudgeMetadata'
import { reportStore } from '@/stores/reportStore'

const props = defineProps<{ submissionId: string }>()
const run = computed(() => reportStore().isAnonymized(props.submissionId) ? undefined : getEjudgeSubmission(props.submissionId))
const russian = computed(() => ejudgeMetadata.value?.locale_id === 1)
</script>

<style scoped>
.ejudge-submission {
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 0.875rem;
  line-height: 1.4;
  border-top: 1px solid currentColor;
  padding-top: 0.5rem;
}
.ejudge-submission a {
  text-decoration: underline;
}
</style>
